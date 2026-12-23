#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""v0.4 收口对账（T33）：45/13/3 + 产品/目录/文档计数的一次性核对。

为什么要有这个脚本
==================
阶段 B–F 把 **61 条 unlock 实测**（45 VERIFIED / 13 CHANNEL_OK / 3 DEAD）落到了
`products.json` / `pb_products` / `channel_ok.json` / `dead_cmds.json`，又把条数写进了
`README.md` / `docs/REFERENCE.md` / `接口维护总册.md` / `docs/productization-mapping-v0.4.md`。这些数字散在
5 个文件里，任何一处手改都会漂 —— 这里做**机械对账**（只读，不联网、不改文件）：

1. `research/unlocked/registry.json`：61 目标 = 45 / 13 / 3；
2. `products.json`：525 / 50，`_meta` 与实际一致；
3. 每条 VERIFIED 的**主入口唯一**（products ∪ pb_products ∪ 7 条具名方法；双入口 1 条例外）
   且 `ctl_verified` 能追到 `ctl_map`；
4. 13 CHANNEL_OK / 3 DEAD **不在产品表**里，且各有去处（`channel_ok.json` / `dead_cmds.json` 带替代）；
5. `ctlmap.stats()`：total 802 / verified 546 / verified_rows 422 / dead 39 / channel_ok 13 / form_measured 21；
6. `docs/productization-mapping-v0.4.md`：§2 有 45 行编号映射 + 合计行；
7. `接口维护总册.md`：575 条总表口径 + §8 unlock 成果节；
8. `README.md` + `docs/REFERENCE.md`：徽章与「无旧数字」查落地页，正文计数查参考手册
   （2026-12 起旧正文连同生成块迁到 `docs/REFERENCE.md`，README 收敛成落地页）；
9. `tdxdata/client.py` 行数 ≤ 520（门面约束）。

用法::

    python3 tools/verify_v0_4.py          # 全 PASS 退出 0，否则 1
    python3 tools/verify_v0_4.py --json   # 末尾附一行 JSON
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tdxdata import domains                      # noqa: E402
from tdxdata._engine import ctlmap                # noqa: E402

REGISTRY = os.path.join(ROOT, "research", "unlocked", "registry.json")
PRODUCTS = os.path.join(ROOT, "tdxdata", "data", "products.json")
CTL_MAP = os.path.join(ROOT, "tdxdata", "_engine", "catalog", "ctl_map.json")
CHANNEL_OK = os.path.join(ROOT, "tdxdata", "_engine", "catalog", "channel_ok.json")
DEAD = os.path.join(ROOT, "tdxdata", "_engine", "catalog", "dead_cmds.json")
MAPPING_DOC = os.path.join(ROOT, "docs", "productization-mapping-v0.4.md")
MAINT_DOC = os.path.join(ROOT, "接口维护总册.md")
README = os.path.join(ROOT, "README.md")
#: 完整参考（2026-12 起承载旧 README 的正文计数与 A1–A16 附录；README 只是落地页）
REFERENCE = os.path.join(ROOT, "docs", "REFERENCE.md")
CLIENT_PY = os.path.join(ROOT, "tdxdata", "client.py")

#: registry 状态基数（2026-12-21/22 实测口径，改它必须同步改测试与文档）
EXPECT_VERIFIED = 45
EXPECT_CHANNEL_OK = 13
EXPECT_DEAD = 3
EXPECT_TARGETS = 61

#: 产品表 / 目录统计（与 tests/test_core.py、tests/test_ctlmap.py、tools/gate.py 同一口径）
EXPECT_PRODUCTS = 525
EXPECT_PB_PRODUCTS = 50
EXPECT_TOTAL = 802
EXPECT_CTL_VERIFIED = 546
EXPECT_VERIFIED_ROWS = 422
EXPECT_DEAD_CMDS = 39
EXPECT_FORM_MEASURED = 21

#: 7 条「主入口 = 既有具名方法」的命令（归一化点号形态 → 方法名）
NAMED_METHODS = {
    "HQServ.PBTipinfo": "get_stock_tips",
    "HQServ.PBPzxh": "get_intraday_signals",
    "HQServ.PBQQUnderly2": "option_underlyings",
    "HQServ.PBQQMonth": "option_months",
    "HQServ.PBQQTXCode2": "get_option_chain",
    "HQServ.PBSample": "get_intraday_samples",
    "HQServ.PBTickEx": "get_ticks",
}

#: §10-2：同命令双入口的唯一例外（00105 表格走 get + 00104 原始通道走 call_pb）
DOUBLE_ENTRY = {"CWServ.phbkf10_cpbd"}
#: registry 里唯一不带命名空间的短名 → 补全为点号全名
ALIASES = {"phbkf10_cpbd": "CWServ.phbkf10_cpbd"}

#: `tdxdata/client.py` 门面行数上界（T21 约束）
MAX_CLIENT_LINES = 520


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _norm(cmd: str) -> str:
    c = (cmd or "").replace(":", ".", 1)
    return ALIASES.get(c, c)


def check() -> list:
    """跑全部对账，返回 `[(项名, bool, 说明)]`。"""
    out: list = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        out.append((name, bool(ok), detail))

    # ── 1. registry 基数 ────────────────────────────────────────────────
    targets = _load(REGISTRY)["targets"]
    by_status: dict = {}
    for key, rec in targets.items():
        by_status.setdefault(rec.get("status"), []).append(_norm(key))
    n_v = len(by_status.get("VERIFIED", []))
    n_c = len(by_status.get("CHANNEL_OK", []))
    n_d = len(by_status.get("DEAD", []))
    add("registry 61 = 45 VERIFIED / 13 CHANNEL_OK / 3 DEAD",
        (len(targets), n_v, n_c, n_d) == (EXPECT_TARGETS, EXPECT_VERIFIED, EXPECT_CHANNEL_OK, EXPECT_DEAD),
        "targets=%d VERIFIED=%d CHANNEL_OK=%d DEAD=%d" % (len(targets), n_v, n_c, n_d))

    # ── 2. products.json 条数与 _meta ───────────────────────────────────
    payload = _load(PRODUCTS)
    products = payload["products"]
    pb_products = payload["pb_products"]
    add("products.json 525 / pb_products 50",
        len(products) == EXPECT_PRODUCTS and len(pb_products) == EXPECT_PB_PRODUCTS,
        "products=%d pb_products=%d" % (len(products), len(pb_products)))
    meta = payload.get("_meta", {})
    add("_meta.PRODUCTS / PB_PRODUCTS 与文件一致",
        meta.get("PRODUCTS") == len(products) and meta.get("PB_PRODUCTS") == len(pb_products),
        "_meta.PRODUCTS=%r _meta.PB_PRODUCTS=%r" % (meta.get("PRODUCTS"), meta.get("PB_PRODUCTS")))
    dom_counts: dict = {}
    for name, spec in products.items():
        dom = domains.domain_of(spec.get("cmd", ""))
        dom_counts[dom] = dom_counts.get(dom, 0) + 1
    add("_meta.域统计 与 domain_of 现算一致",
        meta.get("域统计") == dom_counts,
        "" if meta.get("域统计") == dom_counts else "不一致：%r" % (meta.get("域统计"),))

    # ── 3. VERIFIED 主入口唯一 + ctl 可追溯 ─────────────────────────────
    prod_cmds = {str(s.get("cmd", "")) for s in products.values()}
    pb_cmds = {str(s.get("cmd", "")) for s in pb_products.values()}
    ctl_map = _load(CTL_MAP).get("commands", {})
    no_entry, multi, bad_ctl, bad_status = [], [], [], []
    for cmd in by_status.get("VERIFIED", []):
        if ctlmap.status(cmd) != "verified":
            bad_status.append((cmd, ctlmap.status(cmd)))
        hits = []
        if cmd in prod_cmds:
            hits.append("products")
        if cmd in pb_cmds:
            hits.append("pb_products")
        if cmd in NAMED_METHODS:
            hits.append("method")
        if not hits:
            no_entry.append(cmd)
        elif len(hits) > 1 and cmd not in DOUBLE_ENTRY:
            multi.append((cmd, hits))
        rec_key = None
        for key, rec in targets.items():
            if _norm(key) == cmd:
                rec_key = rec
                break
        want_ctl = (rec_key or {}).get("ctl_verified")
        got_ctl = ctlmap.ctl_for(cmd)
        if want_ctl is not None and got_ctl != want_ctl:
            bad_ctl.append((cmd, want_ctl, got_ctl))
    add("45 条 VERIFIED 各有主入口（双入口仅 bkf10_cpbd）且 status()==verified",
        not no_entry and not multi and not bad_status,
        "无入口=%s 多入口=%s status≠verified=%s" % (no_entry, multi, bad_status))
    add("registry.ctl_verified == ctlmap.ctl_for(cmd)",
        not bad_ctl, "不符=%s" % (bad_ctl,))
    add("7 条具名方法命令不在产品表里",
        not (set(NAMED_METHODS) & (prod_cmds | pb_cmds)),
        "%s" % sorted(set(NAMED_METHODS) & (prod_cmds | pb_cmds)))

    # ── 4. CHANNEL_OK / DEAD 去处与「不许进产品表」───────────────────────
    ck = _load(CHANNEL_OK)["commands"]
    dead = _load(DEAD)
    dead_cmds = {k for k in dead if isinstance(dead[k], dict)}
    add("channel_ok.json 13 条 == registry CHANNEL_OK",
        len(ck) == EXPECT_CHANNEL_OK and set(ck) == set(by_status.get("CHANNEL_OK", [])),
        "json=%d" % len(ck))
    add("CHANNEL_OK 不在产品表",
        not (set(ck) & (prod_cmds | pb_cmds)),
        "%s" % sorted(set(ck) & (prod_cmds | pb_cmds)))
    add("dead_cmds.json 39 条且含 registry 的 3 条 DEAD（带替代）",
        len(dead_cmds) == EXPECT_DEAD_CMDS and set(by_status.get("DEAD", [])) <= dead_cmds,
        "json=%d 缺=%s" % (len(dead_cmds), sorted(set(by_status.get("DEAD", [])) - dead_cmds)))
    no_alt = [k for k in by_status.get("DEAD", []) if not (dead.get(k) or {}).get("替代")]
    add("3 条 DEAD 都写了「替代」字段", not no_alt, "%s" % no_alt)
    add("DEAD 不在产品表", not (set(by_status.get("DEAD", [])) & (prod_cmds | pb_cmds)),
        "%s" % sorted(set(by_status.get("DEAD", [])) & (prod_cmds | pb_cmds)))

    # ── 5. ctlmap.stats() 计数 ──────────────────────────────────────────
    st = ctlmap.stats()
    got = (st.get("total"), st.get("verified"), st.get("verified_rows"),
           st.get("dead"), st.get("channel_ok"), st.get("form_measured"))
    want = (EXPECT_TOTAL, EXPECT_CTL_VERIFIED, EXPECT_VERIFIED_ROWS,
            EXPECT_DEAD_CMDS, EXPECT_CHANNEL_OK, EXPECT_FORM_MEASURED)
    add("ctlmap.stats() = 802/546/422/39/13/21", got == want, "实际 %r" % (got,))

    # ── 6. 映射表文档 45 行 ─────────────────────────────────────────────
    mapping = _read(MAPPING_DOC)
    numbered = re.findall(r"^\|\s*(\d+)\s*\|", mapping, re.M)
    add("docs/productization-mapping-v0.4.md §2 有 45 行编号映射",
        sorted(int(x) for x in numbered if x.isdigit()) == list(range(1, 46)),
        "编号行 %d 条" % len(numbered))
    add("映射表有合计行（P=23 / B=10 / M=7 / R=5）",
        "| **合计** | **45 条**（P=23 / B=10 / M=7 / R=5）" in mapping.replace("\r\n", "\n"),
        "")

    # ── 7. 总册口径 ─────────────────────────────────────────────────────
    maint = _read(MAINT_DOC).replace("\r\n", "\n")
    add("总册 §2 标题 575 条 = 525 表格 + 50 非表格通道",
        "## 2. 已注册接口总表（products.json, 575 条 = 525 表格 + 50 非表格通道）" in maint,
        "")
    add("总册 §8 unlock 成果节存在（45/13/3）",
        "## 8. unlock 攻坚成果（2026-12-21/22：45 VERIFIED / 13 CHANNEL_OK / 3 DEAD）" in maint,
        "")

    # ── 8. README（落地页）徽章 + 参考手册正文计数 ───────────────────────
    readme = _read(README)
    reference = _read(REFERENCE)
    badge_products = re.search(r"%E6%95%B0%E6%8D%AE%E4%B8%AD%E5%BF%83%E4%BA%A7%E5%93%81-(\d+)-orange",
                               readme)
    add("README 产品徽章 == %d" % EXPECT_PRODUCTS,
        bool(badge_products) and int(badge_products.group(1)) == EXPECT_PRODUCTS,
        badge_products.group(1) if badge_products else "徽章缺失")
    # 正面 token（正文计数）在参考手册里查；旧数字在**两份**里都不许出现。
    tokens = [
        ("525 个数据产品", True),
        ("（525 个产品 + 50 PB 通道）", True),
        ("（525 个表格 + 50 个 PB 通道）", True),
        ("检索 525 个表格产品（--pb 查 50 个 PB 通道）", True),
        ("检索 802 条命令目录", True),
        ("525 个产品、17 个域", True),
        ("575 条已注册接口总表（525 表格 + 50 非表格通道）", True),
        ("### A16 数据中心产品索引（525 个）", True),
        ("→ **39 条**", True),
    ]
    bad_tokens = [t for t, want_present in tokens
                  if (t in reference) != want_present]
    stale_tokens = ["502 个", "500 条命令目录", "800 条命令目录",
                    "542 条已注册", "40 个 PB"]
    for label, text in (("README.md", readme), ("docs/REFERENCE.md", reference)):
        bad_tokens += ["%s@%s" % (t, label) for t in stale_tokens if t in text]
    add("README/REFERENCE 正文计数与产品/目录一致（无旧数字残留）",
        not bad_tokens, "不符=%s" % bad_tokens)

    # ── 9. client.py 行数门面约束 ───────────────────────────────────────
    n_lines = sum(1 for _ in open(CLIENT_PY, "rb"))
    add("tdxdata/client.py 行数 ≤ %d" % MAX_CLIENT_LINES,
        n_lines <= MAX_CLIENT_LINES, "%d 行" % n_lines)

    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="tdxdata v0.4 收口对账（只读、离线）")
    ap.add_argument("--json", action="store_true", help="末尾输出一行 JSON 摘要")
    args = ap.parse_args(argv)

    checks = check()
    print("=" * 78)
    print("tdxdata v0.4 收口对账（45/13/3 + 产品/目录/文档计数）")
    print("=" * 78)
    for name, ok, detail in checks:
        print("[%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  —— " + detail) if detail else ""))
    failed = [c for c in checks if not c[1]]
    print("-" * 78)
    print("汇总：%d/%d PASS%s" % (len(checks) - len(failed), len(checks),
                                 "" if not failed else "，FAIL：" + ", ".join(c[0] for c in failed)))
    if args.json:
        print(json.dumps({"passed": len(checks) - len(failed), "total": len(checks),
                          "failed": [c[0] for c in failed]}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
