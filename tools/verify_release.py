#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""发布产物校验：把 `dist/*.whl` 装进临时 venv，逐项断言包内容（T32）。

为什么要单独一个脚本
--------------------
`tests/test_packaging.py` 测的是「源码树能被打进 wheel」（`build`/`pip install --target`），
但**发布**要确认的是**磁盘上那个 wheel 文件**装出来是对的：版本双路一致、无运行期依赖、
数据文件（525 产品 / 9 个 catalog json / py.typed）都在包里、控制台脚本能跑。

口径（全离线，纯标准库）
------------------------
1. 找到 wheel（默认 `dist/` 下最新的 `tdxdata-*.whl`，可用 `--wheel` 指定）；
2. `python3 -m venv` 建临时 venv（`ensurepip` 自带 pip，不联网）；
3. `pip install --no-deps --no-index <wheel>`（`--no-index` 保证不偷偷上网拉依赖）；
4. 在 venv 的解释器里跑探针子进程，收集事实后**在这里**断言并打印 PASS/FAIL；
5. 断言项：版本 `0.4.0`（import 路 == metadata 路）、`Requires-Dist` 只有 extra（无运行期依赖）、
   `import tdxdata` 成功、`tdxdata --help` 退出码 0、`products()` 525 / `pb_products()` 50、
   `ctlmap.status("HQServ.hq_nlp_db") == "verified"`、`py.typed` 在包内、catalog 9 个 json 齐全。

用法::

    python3 tools/verify_release.py                # 默认取 dist/ 最新 wheel
    python3 tools/verify_release.py --wheel dist/tdxdata-0.4.0-py3-none-any.whl
    python3 tools/verify_release.py --list         # 只列出将在 dist/ 找哪个文件
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import venv

#: 期望版本（与 `tdxdata/_version.py` 同步；发布前 bump 两处）
EXPECT_VERSION = "0.4.0"
#: 期望产品数（`products.json` → `products`）
EXPECT_PRODUCTS = 525
#: 期望非表格/PB 通道数（`products.json` → `pb_products`）
EXPECT_PB = 50
#: 期望 catalog json 数（`tdxdata/_engine/catalog/*.json`）
EXPECT_CATALOG_JSONS = 9
#: 期望一个「随包正确加载」的目录抽样（unlock 2026-12-21 实测出数的 PB 命令）
EXPECT_VERIFIED_CMD = "HQServ.hq_nlp_db"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")

#: venv 探针脚本：只收集事实并打印一行 JSON（断言在宿主进程里做，失败信息统一）
_PROBE = r"""
import importlib.metadata as md
import json
import os

import tdxdata

pkg_dir = os.path.dirname(os.path.abspath(tdxdata.__file__))
catalog_dir = os.path.join(pkg_dir, "_engine", "catalog")
facts = {
    "module_version": tdxdata.__version__,
    "dist_version": md.version("tdxdata"),
    "requires": sorted(md.requires("tdxdata") or []),
    "pkg_dir": pkg_dir,
    "py_typed": os.path.exists(os.path.join(pkg_dir, "py.typed")),
    "catalog_jsons": sorted(f for f in os.listdir(catalog_dir) if f.endswith(".json")),
    "products": len(tdxdata.Client(clock_probe=False).products()),
    "pb_products": len(tdxdata.Client(clock_probe=False).pb_products()),
    "status_sample": tdxdata.ctlmap.status(%r),
}
print(json.dumps(facts, ensure_ascii=False))
""" % EXPECT_VERIFIED_CMD


def find_wheel(dist_dir: str = DIST) -> str | None:
    """返回 `dist/` 下最新的 `tdxdata-*.whl`；找不到返回 None。"""
    cands = glob.glob(os.path.join(dist_dir, "tdxdata-*.whl"))
    if not cands:
        return None
    return max(cands, key=os.path.getmtime)


def _run(cmd: list[str], cwd: str | None = None, timeout: int = 300) -> subprocess.CompletedProcess:
    """跑子进程并捕获文本输出（永不抛非零退出码，由调用方判）。"""
    return subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, timeout=timeout)


def _report(checks: list[tuple[str, bool, str]]) -> int:
    """打印逐项 PASS/FAIL，返回进程退出码（全过 0，否则 1）。"""
    print("=" * 84)
    print("tdxdata 发布产物校验（wheel → 临时 venv → 逐项断言）")
    print("=" * 84)
    for name, ok, detail in checks:
        print("[%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  —— " + detail) if detail else ""))
    failed = [c for c in checks if not c[1]]
    print("-" * 84)
    print("汇总：%d/%d PASS%s" % (len(checks) - len(failed), len(checks),
                                 "" if not failed else "，FAIL：" + ", ".join(c[0] for c in failed)))
    return 0 if not failed else 1


def verify(wheel: str, keep: bool = False, quiet: bool = False) -> int:
    """把 wheel 装进临时 venv 并校验；返回退出码。"""
    checks: list[tuple[str, bool, str]] = []
    if not os.path.isfile(wheel):
        return _report([("wheel 存在", False, wheel)])

    tmp = tempfile.mkdtemp(prefix="tdxdata_release_")
    venv_dir = os.path.join(tmp, "venv")
    try:
        builder = venv.EnvBuilder(with_pip=True, clear=True)
        builder.create(venv_dir)
        py = os.path.join(venv_dir, "bin", "python")
        if not os.path.exists(py):
            py = os.path.join(venv_dir, "Scripts", "python.exe")
        checks.append(("建临时 venv", os.path.exists(py), venv_dir))

        inst = _run([py, "-m", "pip", "install", "--no-deps", "--no-index", "--quiet", wheel])
        checks.append(("pip install --no-deps --no-index", inst.returncode == 0,
                       (inst.stderr or inst.stdout).strip().splitlines()[-1]
                       if inst.returncode != 0 else os.path.basename(wheel)))

        # 关键：探针 cwd 必须在临时目录 —— 若留在仓库根，`import tdxdata` 会先命中源码树
        probe = _run([py, "-c", _PROBE], cwd=tmp)
        facts: dict = {}
        if probe.returncode == 0 and probe.stdout.strip():
            try:
                facts = json.loads(probe.stdout.strip().splitlines()[-1])
            except ValueError:
                facts = {}
        checks.append(("import tdxdata（venv 内）", bool(facts),
                       probe.stderr.strip().splitlines()[-1]
                       if probe.returncode != 0 and probe.stderr.strip() else ""))

        if facts:
            in_venv = os.path.abspath(facts.get("pkg_dir", "")).startswith(
                os.path.abspath(venv_dir) + os.sep)
            checks.append(("包从 venv site-packages 加载（非源码树）", in_venv,
                           facts.get("pkg_dir", "")))
            checks.append(("版本 == %s（import 路）" % EXPECT_VERSION,
                           facts.get("module_version") == EXPECT_VERSION,
                           "实际 %r" % facts.get("module_version")))
            checks.append(("版本 == %s（metadata 路）" % EXPECT_VERSION,
                           facts.get("dist_version") == EXPECT_VERSION,
                           "实际 %r" % facts.get("dist_version")))
            runtime_reqs = [r for r in facts.get("requires", []) if "; extra ==" not in r]
            checks.append(("无运行期依赖（Requires-Dist）", not runtime_reqs,
                           "extra 仅 %s" % facts.get("requires") if runtime_reqs else "空"))
            checks.append(("products() == %d" % EXPECT_PRODUCTS,
                           facts.get("products") == EXPECT_PRODUCTS,
                           "实际 %r" % facts.get("products")))
            checks.append(("pb_products() == %d" % EXPECT_PB,
                           facts.get("pb_products") == EXPECT_PB,
                           "实际 %r" % facts.get("pb_products")))
            checks.append(("ctlmap.status(%r) == verified" % EXPECT_VERIFIED_CMD,
                           facts.get("status_sample") == "verified",
                           "实际 %r" % facts.get("status_sample")))
            checks.append(("py.typed 在包内", bool(facts.get("py_typed")),
                           facts.get("pkg_dir", "")))
            checks.append(("catalog json == %d 个" % EXPECT_CATALOG_JSONS,
                           len(facts.get("catalog_jsons", [])) == EXPECT_CATALOG_JSONS,
                           ", ".join(facts.get("catalog_jsons", []))))

        cli = os.path.join(venv_dir, "bin", "tdxdata")
        if not os.path.exists(cli):
            cli = os.path.join(venv_dir, "Scripts", "tdxdata.exe")
        if os.path.exists(cli):
            help_run = _run([cli, "--help"])
            checks.append(("tdxdata --help 退出码 0", help_run.returncode == 0,
                           help_run.stdout.strip().splitlines()[0] if help_run.stdout.strip() else ""))
        else:
            help_run = _run([py, "-m", "tdxdata", "--help"])
            checks.append(("python -m tdxdata --help 退出码 0", help_run.returncode == 0,
                           help_run.stdout.strip().splitlines()[0] if help_run.stdout.strip() else ""))
    finally:
        if keep:
            print("保留临时目录：%s" % tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    if quiet:
        print(json.dumps({"wheel": wheel, "checks": checks}, ensure_ascii=False))
    return _report(checks)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="tdxdata 发布产物校验（wheel → 临时 venv → 断言）")
    ap.add_argument("--wheel", default=None, help="指定 wheel 文件（默认取 dist/ 最新）")
    ap.add_argument("--list", action="store_true", help="只打印将要校验的 wheel 并退出")
    ap.add_argument("--keep", action="store_true", help="保留临时 venv（排障用）")
    ap.add_argument("--quiet", action="store_true", help="额外输出一行 JSON 摘要")
    args = ap.parse_args(argv)

    wheel = args.wheel or find_wheel()
    if args.list:
        print(wheel or "（dist/ 下没有 tdxdata-*.whl，先构建）")
        return 0 if wheel else 1
    if not wheel:
        print("找不到 wheel：请先 `python3 -m pip wheel . --no-deps --no-build-isolation -w dist`")
        return 1
    print("wheel：%s" % wheel)
    return verify(wheel, keep=args.keep, quiet=args.quiet)


if __name__ == "__main__":
    sys.exit(main())
