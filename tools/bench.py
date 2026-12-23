# -*- coding: utf-8 -*-
r"""离线性能基准（v0.4 架构 §5.1 的指标表）—— 零网络、零第三方依赖。

为什么要有它
------------
"重构后更快/没更慢"这句话如果不带**同一把尺子量出来的两个数**，就只是一句态度。
本脚本把 §5.1 的 7 个指标各写成一段可复现的测法（全部离线：本地 fixtures，
`Client(clock_probe=False)` + 直接往 `TTLCache` 塞值，一次网络都不发），
并支持：

* `--save FILE`     把这次实测落盘（`tools/bench_baseline_0.3.0.json` 就是这么来的）；
* `--compare FILE`  与落盘的一次对账：`baseline → now`、比值、是否达到阈值；
* `--only KEY,KEY`  只跑几个指标（快速冒烟）；
* `--root DIR`      把被测代码指向另一棵代码树（eg. `git worktree add` 出来的 0.3.0）；
* `--importtime`    附 `-X importtime` 的 top 模块（import 侧的结论要能复核）。

判据（口径写死）
----------------
| 指标 | 测法 | 阈值 |
|---|---|---|
| `import_ms` | 5 次子进程 `import tdxdata` 墙钟中位数 | ≤ 0.90×（比值） |
| `parse_us` | 1000 次 `session.parse(<6KB ResultSets>)` 均值 | ≤ 0.85× |
| `parse_union_us` | 1000 次 `session.parse(<5 RS 多表>)` 均值 | ≤ 0.85× |
| `get_cache_hit_us` | 200 次 `get("lhb")` 命中 `TTLCache` 均值 | ≤ 1000 µs（绝对值） |
| `build_body_us` | 1000 次 `ctlmap.fill` + `build_body` 均值 | ≤ 0.90× |
| `pb_decode_us` | 500 次 `pb.decode+parse_table` 与 `PBSample` 解码均值 | ≤ 0.90× |
| `mem_mb` | `tracemalloc` peak（200 次 cache-hit get 后 + `gc.collect()`） | ≤ 1.20× |

用法
----
    python tools/bench.py                                  # 全跑（表格 + JSON）
    python tools/bench.py --json                           # 只出 JSON
    python tools/bench.py --only import_ms,parse_us
    python tools/bench.py --save /tmp/now.json
    python tools/bench.py --compare tools/bench_baseline_0.3.0.json [--strict]
    python tools/bench.py --root /tmp/tdx_030 --save tools/bench_baseline_0.3.0.json
    python tools/bench.py --importtime

退出码：默认 0（`--compare` 不达标也只报告）；加 `--strict` 时有不达标即 1。
"""
from __future__ import annotations

import argparse
import base64
import gc
import json
import os
import statistics
import subprocess
import sys
import time
import tracemalloc

_HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(_HERE)
FIXTURE_DIR = os.path.join(REPO_ROOT, "tests", "fixtures", "perf")

#: 全部指标（顺序即输出顺序）。`unit` 用于表格与 JSON。
METRICS = [
    ("import_ms", "ms"),
    ("parse_us", "µs"),
    ("parse_union_us", "µs"),
    ("get_cache_hit_us", "µs"),
    ("build_body_us", "µs"),
    ("pb_decode_us", "µs"),
    ("mem_mb", "MB"),
]

UNITS = dict(METRICS)

#: 阈值：`("ratio", x)` = now/baseline ≤ x；`("abs", y)` = now ≤ y。
LIMITS = {
    "import_ms": ("ratio", 0.90),
    "parse_us": ("ratio", 0.85),
    "parse_union_us": ("ratio", 0.85),
    "get_cache_hit_us": ("abs", 1000.0),
    "build_body_us": ("ratio", 0.90),
    "pb_decode_us": ("ratio", 0.90),
    "mem_mb": ("ratio", 1.20),
}

N_ITERS = {
    "import_ms": 5,
    "parse_us": 1000,
    "parse_union_us": 1000,
    "get_cache_hit_us": 200,
    "build_body_us": 1000,
    "pb_decode_us": 500,
    "mem_mb": 200,
}

#: 缓存命中的那个产品（`lhb` 是库里最常被拿来做例子的数据中心产品）。
_CACHE_PRODUCT = "lhb"
_CACHE_KW = {"date": "2026-10-23"}


# ══════════════════════════════════════════════════════════════════════════
# fixtures（确定性生成；产物入仓，`--regen-fixtures` 可重建）
# ══════════════════════════════════════════════════════════════════════════
def regen_fixtures() -> list[str]:
    """重建 `tests/fixtures/perf/` 里的 3 个 fixture（内容确定性，无随机数）。"""
    os.makedirs(FIXTURE_DIR, exist_ok=True)
    written = []

    # ① rs_small.json：1 张表 80 行 × 8 列（≈6KB），走 `parse` 的 PASS 路径
    cols = ["N001", "N002", "N003", "N004", "N005", "N006", "N007", "N008"]
    rows = [["%06d" % (600000 + i), "%.2f" % (10.5 + i), "%.2f" % (1.25 * i),
             "%.3f" % (0.001 * i), "%d" % (1000 * i), "2026-10-23",
             "第%d行" % i, "%.4f" % (3.14159 * i)] for i in range(80)]
    small = {"ErrorCode": 0, "ErrorInfo": "",
             "ResultSets": [{"ColName": cols, "Content": rows}]}
    p = os.path.join(FIXTURE_DIR, "rs_small.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(small, f, ensure_ascii=False, separators=(",", ":"))
    written.append(p)

    # ② rs_union.json：5 张 ResultSet（列名并集 > 主表列），中间夹一张整行 null 占位表
    def _rs(names, nrow, tag):
        return {"ColName": names,
                "Content": [["%s-%d-%s" % (n, r, tag) for n in names]
                            for r in range(nrow)]}

    union = {"ErrorCode": 0, "ErrorInfo": "", "ResultSets": [
        _rs(["N001", "N002", "N003"], 3, "A"),          # 主表（3 行 × 3 列）
        {"ColName": ["N001", "N002", "N003"], "Content": [[None, None, None]]},
        _rs(["N001", "N004", "N005", "N006"], 2, "B"),
        {"ColName": [], "ColDes": ["N002", "N007"], "Content": []},
        _rs(["N008", "N009", "N010", "N011", "N012"], 1, "C"),
    ]}
    p = os.path.join(FIXTURE_DIR, "rs_union.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(union, f, ensure_ascii=False, separators=(",", ":"))
    written.append(p)

    # ③ pbsample.bin：真实抓包的 `HQServ.PBSample` 应答体（139 点 × float32）
    p = os.path.join(FIXTURE_DIR, "pbsample.bin")
    with open(p, "wb") as f:
        f.write(base64.b64decode(_PBSAMPLE_B64))
    written.append(p)

    # ④ pbextick_hist.bin：抄一份 `tests/fixtures/pb_new/pbextick_600519_hist.bin`
    #    （50 行 × 7 列的 PBExtTick，`pb.decode + pb.parse_table` 的输入）
    src = os.path.join(REPO_ROOT, "tests", "fixtures", "pb_new",
                       "pbextick_600519_hist.bin")
    p = os.path.join(FIXTURE_DIR, "pbextick_hist.bin")
    with open(src, "rb") as f:
        data = f.read()
    with open(p, "wb") as f:
        f.write(data)
    written.append(p)
    return written


#: `HQServ.PBSample` 真实应答体（582 B，已剥壳的 protobuf，base64 原文抄自
#: `tests/test_pb_sample.py::_SAMPLE_B64`，同一份抓包证据，不另造数据）。
#: 来源：PCAPdroid 抓包 msgid=168 / ctl `0x11`：field5=240（全天上限）、
#: field7=139（本帧点数）、field8=139 个 float32 分时点位。
_PBSAMPLE_B64 = (
    "EAEaBjk5OTk5OSABKPABNWmgZEU4iwFCrATDbGJF1TNiRc6uYUUy8GFFN+VhRWR4YUVoaWFFz3VhRVEwYUUDN2FFbz9h"
    "RfM9YUVAz2FFPY5hRT08YUXDXGFFW0ZhRYo1YUUPwmBFMNxgRSB1YUXYjmFF75RhRSyBYUUEDmFFEuhgRYS9YEUskmBF"
    "G2BgRYN2YEXBhGBFLaNgRTJwYEX9W2BF4XhgRRI7YEXcMGBFdSdgRdUuYEWAXmBF+XtgRaNGYEXlF2BFNuhfRRy/X0Uk"
    "rV9F16tfRbW2X0WWm19Fw2xfRRabX0XcZWBFirtgRW3SYEWuHGFFtIBgRWJyYEVwe2BF6hVgRR/6X0VeXmBFJ99gRc5D"
    "YUUUf2FFM6JhRUe+YUW4UGFFZ3ZhRbEvYUWmfmFFwJZhRU1cYUXhP2FFGWthRaNAYUVeh2FF7U5hRcwEYUVS+WBFzwVh"
    "RZhzYUUOOmJFTUdiRcWKYkWvbmJFsxpiRdcTYkUH/WFF5HFiRd5JYkUXB2JF8+1hRYY+YkVoAmJFWehhRQv0YUVoCmJF"
    "f9lhRVHtYUU0vWFFznhhRRauYUXfwWFFQKthRUS5YUUbymFF0JBhRQHAYUWA6GFFO6lhRZqVYUVWyWFFA69hRWLYYUXM"
    "E2JF4/dhRd79YUXxFWJFVV1iRfjhYUUpp2JFHvZiRX8YY0X5AmNFEdliRSAiY0XkbGNFbZBjRa66Y0VjuGNFBXxjRZAr"
    "Y0W1qGNFlttjRcvyY0XvzWNFutdjRVcdZEXG4GNF"
)


def _fixture_path(name: str) -> str:
    return os.path.join(FIXTURE_DIR, name)


def _fixture_bytes(name: str) -> bytes:
    with open(_fixture_path(name), "rb") as f:
        return f.read()


# ══════════════════════════════════════════════════════════════════════════
# 被测代码的定位（`--root` 允许指向另一棵树，例如 0.3.0 的 worktree）
# ══════════════════════════════════════════════════════════════════════════
def setup_code_root(root: str | None) -> str:
    """把 `sys.path[0]` 指向 `root`，并**核实** `import tdxdata` 拿到的就是那棵树。"""
    root = os.path.abspath(root or REPO_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    sys.path.sort(key=lambda p: 0 if os.path.abspath(p or ".") == root else 1)
    import tdxdata

    got = os.path.dirname(os.path.dirname(os.path.abspath(tdxdata.__file__)))
    if os.path.realpath(got) != os.path.realpath(root):
        raise SystemExit("--root=%s 但 import 到的是 %s" % (root, got))
    return root


# ══════════════════════════════════════════════════════════════════════════
# 各指标（每个都：warm 一次 → 计时 → 返回 (值, 迭代数)）
# ══════════════════════════════════════════════════════════════════════════
def bench_import_ms(root: str, n: int = 5) -> tuple[float, int]:
    """5 次子进程 `import tdxdata` 的**墙钟中位数**（含解释器启动，这就是用户体感）。"""
    env = dict(os.environ)
    env["PYTHONPATH"] = root
    times = []
    for _ in range(n):
        t0 = time.perf_counter()
        proc = subprocess.run([sys.executable, "-c", "import tdxdata"],
                              cwd=root, env=env, capture_output=True)
        times.append((time.perf_counter() - t0) * 1000.0)
        if proc.returncode != 0:                     # pragma: no cover
            raise SystemExit("子进程 import tdxdata 失败：%s"
                             % proc.stderr.decode("utf-8", "replace"))
    return statistics.median(times), n


def _parse_metric(fixture: str, n: int) -> tuple[float, int]:
    from tdxdata._engine import session as S

    payload = _fixture_bytes(fixture)
    S.parse(payload)                                 # warm（让 json 模块的缓存就位）
    t0 = time.perf_counter()
    for _ in range(n):
        S.parse(payload)
    return (time.perf_counter() - t0) / n * 1e6, n


def bench_parse_us(_root: str, n: int = 1000) -> tuple[float, int]:
    return _parse_metric("rs_small.json", n)


def bench_parse_union_us(_root: str, n: int = 1000) -> tuple[float, int]:
    return _parse_metric("rs_union.json", n)


def _cache_hit_client():
    """造一个**只走缓存命中**的 Client（零网络：`clock_probe=False` + 直接塞缓存）。"""
    import tdxdata
    from tdxdata._engine.cache import TTLCache, cache_key
    from tdxdata.client import _fill
    from tdxdata.models import Table

    c = tdxdata.Client(cache=TTLCache(ttl=3600), clock_probe=False)
    spec = c._products[_CACHE_PRODUCT]
    params = _fill(spec["params"], dict(_CACHE_KW), _CACHE_PRODUCT)
    key = cache_key(spec["cmd"], params, None)
    table = Table(cols=["N001", "N002"],
                  rows=[{"N001": "600519", "N002": "1"}], cmd=spec["cmd"])
    c._cache.set(key, table, ttl=3600)
    if c._cache.get(key) is None:                    # pragma: no cover
        raise SystemExit("缓存没能预热（cache_key 对不上），bench 会真的去联网")
    return c


def bench_get_cache_hit_us(_root: str, n: int = 200) -> tuple[float, int]:
    c = _cache_hit_client()
    c.get(_CACHE_PRODUCT, **_CACHE_KW)               # warm（provenance 首次盖章）
    t0 = time.perf_counter()
    for _ in range(n):
        c.get(_CACHE_PRODUCT, **_CACHE_KW)
    return (time.perf_counter() - t0) / n * 1e6, n


def bench_build_body_us(_root: str, n: int = 1000) -> tuple[float, int]:
    from tdxdata._engine import ctlmap

    cmd = "CWServ.ph_agf10_gsjj"
    tpl = ctlmap.params_best_for(cmd)
    if tpl is None:                                  # pragma: no cover
        raise SystemExit("目录里没有 %s 的参数模板" % cmd)
    ctlmap.build_body(cmd, ctlmap.fill(tpl, code="600519", date="2026-10-23"))
    t0 = time.perf_counter()
    for _ in range(n):
        ctlmap.build_body(cmd, ctlmap.fill(tpl, code="600519", date="2026-10-23"))
    return (time.perf_counter() - t0) / n * 1e6, n


def bench_pb_decode_us(_root: str, n: int = 500) -> tuple[float, int]:
    from tdxdata._engine import hq_pb, pb

    body = _fixture_bytes("pbextick_hist.bin")        # 50 行 × 7 列（PBExtTick）
    sample = _fixture_bytes("pbsample.bin")           # PBSample 139 点
    pb.parse_table(pb.decode(body))
    hq_pb.decode_intraday_samples(sample)
    t0 = time.perf_counter()
    for _ in range(n):
        pb.parse_table(pb.decode(body))
        hq_pb.decode_intraday_samples(sample)
    return (time.perf_counter() - t0) / n * 1e6, n


def bench_mem_mb(_root: str, n: int = 200) -> tuple[float, int]:
    c = _cache_hit_client()
    c.get(_CACHE_PRODUCT, **_CACHE_KW)
    tracemalloc.start()
    for _ in range(n):
        c.get(_CACHE_PRODUCT, **_CACHE_KW)
    gc.collect()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak / 1024.0 / 1024.0, n


RUNNERS = {
    "import_ms": bench_import_ms,
    "parse_us": bench_parse_us,
    "parse_union_us": bench_parse_union_us,
    "get_cache_hit_us": bench_get_cache_hit_us,
    "build_body_us": bench_build_body_us,
    "pb_decode_us": bench_pb_decode_us,
    "mem_mb": bench_mem_mb,
}


# ══════════════════════════════════════════════════════════════════════════
# `-X importtime` 摘要（import 侧的结论要能复核）
# ══════════════════════════════════════════════════════════════════════════
def importtime_profile(root: str, top: int = 15) -> dict:
    """跑一次 `python -X importtime -c "import tdxdata"`，返回累计耗时 top 模块。"""
    env = dict(os.environ)
    env["PYTHONPATH"] = root
    proc = subprocess.run(
        [sys.executable, "-X", "importtime", "-c", "import tdxdata"],
        cwd=root, env=env, capture_output=True)
    total_us = 0            # `tdxdata` 自己的**累计** import 时间（不含解释器启动）
    rows = []
    for line in proc.stderr.decode("utf-8", "replace").splitlines():
        if not line.startswith("import time:"):
            continue
        body = line[len("import time:"):].strip()
        parts = body.split("|")
        if len(parts) < 3:
            continue
        try:
            self_us = int(parts[0].strip())
            cum_us = int(parts[1].strip())
        except ValueError:
            continue
        name = parts[2].strip()
        if name == "tdxdata":
            total_us = cum_us
        if name.startswith("tdxdata"):
            rows.append((self_us, name))
    rows.sort(reverse=True)
    return {"total_us": total_us,
            "top": [{"module": n, "self_us": u} for u, n in rows[:top]]}


# ══════════════════════════════════════════════════════════════════════════
# 采集 / 对账 / 输出
# ══════════════════════════════════════════════════════════════════════════
def collect(root: str, keys: list[str]) -> dict:
    setup_code_root(root)
    import tdxdata

    metrics = {}
    for key in keys:
        fn = RUNNERS[key]
        value, n = fn(root, N_ITERS[key])
        metrics[key] = {"value": round(value, 3), "unit": UNITS[key], "n": n}
    return {
        "schema": 1,
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "version": getattr(tdxdata, "__version__", "?"),
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "root": os.path.abspath(root),
        "metrics": metrics,
    }


def _limit_text(key: str) -> str:
    kind, val = LIMITS[key]
    return ("≤ %.0f µs" % val) if kind == "abs" else ("≤ %.2f×" % val)


def verdict(key: str, base: float | None, now: float) -> tuple[bool | None, float | None]:
    kind, limit = LIMITS[key]
    if kind == "abs":
        return now <= limit, None
    if base is None or not base:
        return None, None
    ratio = now / base
    return ratio <= limit, ratio


def render_table(report: dict, baseline: dict | None) -> str:
    lines = []
    head = "%-18s %12s %12s %9s %12s %s" % (
        "指标", "baseline", "now", "比值", "阈值", "判定")
    lines.append(head)
    lines.append("-" * len(head))
    bmetrics = (baseline or {}).get("metrics", {})
    for key, unit in METRICS:
        if key not in report["metrics"]:
            continue
        now = report["metrics"][key]["value"]
        base = bmetrics.get(key, {}).get("value")
        ok, ratio = verdict(key, base, now)
        lines.append("%-18s %12s %12s %9s %12s %s" % (
            key,
            ("%.3f" % base) if base is not None else "—",
            "%.3f" % now,
            ("%.2f×" % ratio) if ratio is not None else "—",
            _limit_text(key),
            "—" if ok is None else ("PASS" if ok else "**FAIL**"),
        ))
    lines.append("-" * len(head))
    lines.append("单位：%s" % "；".join("%s=%s" % (k, u) for k, u in METRICS))
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="tdxdata 离线性能基准（v0.4 §5.1）")
    parser.add_argument("--only", default="",
                        help="只跑这些指标（逗号分隔），默认全跑")
    parser.add_argument("--root", default="", help="被测代码树（默认本仓库）")
    parser.add_argument("--save", default="", help="把本次实测写成 JSON 文件")
    parser.add_argument("--compare", default="", help="与落盘的一次对账")
    parser.add_argument("--strict", action="store_true",
                        help="有指标不达标时退出码 1（默认只报告）")
    parser.add_argument("--json", action="store_true", help="stdout 只出 JSON")
    parser.add_argument("--importtime", action="store_true",
                        help="附 `-X importtime` 的 top 模块（import 侧证据）")
    parser.add_argument("--regen-fixtures", action="store_true",
                        help="重建 tests/fixtures/perf/ 的 fixture 后退出")
    parser.add_argument("--list", action="store_true", help="只列指标与阈值")
    args = parser.parse_args(argv)

    if args.regen_fixtures:
        for p in regen_fixtures():
            print("写入 %s" % p)
        return 0

    if args.list:
        for key, unit in METRICS:
            print("  %-18s %-4s %s  n=%d" % (key, unit, _limit_text(key),
                                             N_ITERS[key]))
        return 0

    keys = METRICS and [k for k, _ in METRICS]
    if args.only:
        keys = [k.strip() for k in args.only.split(",") if k.strip()]
        unknown = [k for k in keys if k not in RUNNERS]
        if unknown:
            raise SystemExit("不认识的指标：%s（可选：%s）"
                             % (", ".join(unknown), ", ".join(k for k, _ in METRICS)))

    if not os.path.exists(_fixture_path("rs_small.json")):
        regen_fixtures()

    root = args.root or REPO_ROOT
    report = collect(root, keys)
    baseline = None
    if args.compare:
        with open(args.compare, encoding="utf-8") as f:
            baseline = json.load(f)

    if args.importtime:
        report["importtime"] = importtime_profile(os.path.abspath(root))

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True))
    else:
        print("=" * 78)
        print("tdxdata bench　version=%s　python=%s　root=%s"
              % (report["version"], report["python"], report["root"]))
        print("=" * 78)
        print(render_table(report, baseline))
        if "importtime" in report:
            prof = report["importtime"]
            print("\n-- `-X importtime`：import tdxdata 累计 %.1f ms，top 模块（self）--"
                  % (prof["total_us"] / 1000.0))
            for row in prof["top"]:
                print("   %8.2f ms  %s" % (row["self_us"] / 1000.0, row["module"]))
        print("\n--- bench json ---")
        print(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True))

    if args.save:
        with open(args.save, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
        print("\n已保存 %s" % args.save)

    if args.strict:
        bad = []
        if baseline is None:
            print("--strict 需要 --compare FILE", file=sys.stderr)
            return 2
        for key in keys:
            now = report["metrics"][key]["value"]
            base = baseline.get("metrics", {}).get(key, {}).get("value")
            ok, _ratio = verdict(key, base, now)
            if ok is False:
                bad.append(key)
        if bad:
            print("未达阈值：%s" % ", ".join(bad), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
