# -*- coding: utf-8 -*-
"""`research/unlocked/registry.json` 的落地对账：45 VERIFIED / 13 CHANNEL_OK / 3 DEAD。

为什么要有这个文件
==================
`unlock/unsolved-20261221` 分支的成果是**研究结论**（61 条真机实测，逐条带 `evidence` /
`result`），产品化之后它必须能被**机械对账**：哪 45 条出数了、每条落在哪个入口、
哪 13 条只有通道通、哪 3 条定性 DEAD。少一条、或多出一条"双主入口"，这里立刻红。

对账口径（`docs/arch-productization-v0.4.md` §3）：
  * 每条 VERIFIED **有且仅有一个主入口**，三选一：`products.json`（`get()`）、
    `pb_products`（`call_pb()`）、既有具名方法（`NAMED_METHODS` 那张表）。
  * 唯一例外：`CWServ.phbkf10_cpbd` 的双入口（§10-2）—— 00104 走 `call_pb` 原始通道、
    00105 走 `get("bkf10_cpbd")` 表格产品，两个键**故意共存**（见 `_DOUBLE_ENTRY`）。
  * CHANNEL_OK / DEAD **不许**出现在任何产品表里（它们不是产品）。
  * 可追溯：registry 的 `ctl_verified` 必须等于 `ctl_map.json[cmd].ctl` ——
    "这条命令当时是用哪个 ctl 测出来的"必须还是同一个数。

纯离线：只读 JSON / 只 `getattr` 类对象，不建连。
"""
from __future__ import annotations

import json
import os

import tdxdata
from tdxdata._engine import ctlmap

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REGISTRY = os.path.join(_ROOT, "research", "unlocked", "registry.json")
_PRODUCTS = os.path.join(_ROOT, "tdxdata", "data", "products.json")
_CTL_MAP = os.path.join(_ROOT, "tdxdata", "_engine", "catalog", "ctl_map.json")
_CHANNEL_OK = os.path.join(_ROOT, "tdxdata", "_engine", "catalog", "channel_ok.json")
_DEAD = os.path.join(_ROOT, "tdxdata", "_engine", "catalog", "dead_cmds.json")

#: registry 里 61 条目标的状态基数（2026-12-21~22 实测；改它必须同步改文档与测试）
EXPECT_VERIFIED = 45
EXPECT_CHANNEL_OK = 13
EXPECT_DEAD = 3
EXPECT_TOTAL = 61

#: 7 条「主入口 = 既有具名方法」的映射（§3 表 M 行）。键是**归一化后**的命令名（点号）。
NAMED_METHODS = {
    "HQServ.PBTipinfo": "get_stock_tips",
    "HQServ.PBPzxh": "get_intraday_signals",
    "HQServ.PBQQUnderly2": "option_underlyings",
    "HQServ.PBQQMonth": "option_months",
    "HQServ.PBQQTXCode2": "get_option_chain",
    "HQServ.PBSample": "get_intraday_samples",
    "HQServ.PBTickEx": "get_ticks",
}

#: §10-2：同命令双入口的唯一例外（products 的 00105 表格 + pb_products 的 00104 原始通道）
_DOUBLE_ENTRY = {"CWServ.phbkf10_cpbd"}


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


#: registry 里唯一的不带命名空间的短名（§3 表第 15 行写的就是 `phbkf10_cpbd`）→ 补全成点号形态
_ALIASES = {"phbkf10_cpbd": "CWServ.phbkf10_cpbd"}


def _norm(cmd: str) -> str:
    """把 registry 的历史写法归一到「点号全名」：`HQServ:PBTipinfo` → `HQServ.PBTipinfo`，
    短名 `phbkf10_cpbd` → `CWServ.phbkf10_cpbd`（§9.1 的键名约定）。"""
    c = (cmd or "").replace(":", ".", 1)
    return _ALIASES.get(c, c)


def _targets() -> dict:
    return _load(_REGISTRY)["targets"]


def _cmds_by_status(status: str) -> list:
    return sorted(_norm(k) for k, v in _targets().items() if v.get("status") == status)


def _product_cmds() -> set:
    payload = _load(_PRODUCTS)
    out = {_norm(v.get("cmd", "")) for v in payload["products"].values()}
    return {c for c in out if c}


def _pb_cmds() -> set:
    payload = _load(_PRODUCTS)
    out = {_norm(v.get("cmd", "")) for v in payload["pb_products"].values()}
    return {c for c in out if c}


def _entries_for(cmd: str) -> list:
    """这条命令的**主入口**候选（`products` / `pb_products` / `method:xxx`）。"""
    hits = []
    if cmd in _product_cmds():
        hits.append("products")
    if cmd in _pb_cmds():
        hits.append("pb_products")
    if cmd in NAMED_METHODS:
        hits.append("method:" + NAMED_METHODS[cmd])
    return hits


# ── 1. 计数对账 ────────────────────────────────────────────────────────────
def test_registry_counts_are_frozen():
    """45 / 13 / 3 = 61 —— 与 `docs/productization-mapping-v0.4.md` 的对账一致。"""
    targets = _targets()
    assert len(targets) == EXPECT_TOTAL, len(targets)
    assert len(_cmds_by_status("VERIFIED")) == EXPECT_VERIFIED
    assert len(_cmds_by_status("CHANNEL_OK")) == EXPECT_CHANNEL_OK
    assert len(_cmds_by_status("DEAD")) == EXPECT_DEAD
    # 每条都必须有可复核的证据字段（不是"结论"两字）
    for cmd, rec in targets.items():
        assert rec.get("status") in ("VERIFIED", "CHANNEL_OK", "DEAD"), cmd
        assert isinstance(rec.get("ctl_verified"), int), (cmd, rec.get("ctl_verified"))
        assert rec.get("evidence"), cmd
        assert rec.get("result"), cmd
        assert rec.get("updated"), cmd


# ── 2. 每条 VERIFIED 恰好一个主入口 ────────────────────────────────────────
def test_every_verified_has_exactly_one_entry():
    """45 条出数的接口，每条**有且仅有一个**主入口（§10-2 的双入口例外除外）。"""
    missing, doubled = [], []
    for cmd in _cmds_by_status("VERIFIED"):
        hits = _entries_for(cmd)
        if not hits:
            missing.append(cmd)
        elif len(hits) > 1 and cmd not in _DOUBLE_ENTRY:
            doubled.append((cmd, hits))
    assert not missing, (
        "%d 条 VERIFIED 没有任何入口（产品表/具名方法都没有）：%s" % (len(missing), missing))
    assert not doubled, (
        "%d 条 VERIFIED 出现了多个主入口（只允许 §10-2 的双入口例外）：%s"
        % (len(doubled), doubled))

    # 入口类型分布：P=23 / B=10 / M=7 / R=5（R 与 P 都落 products，故 products 侧 28 条）；
    # pb_products 侧 11 = 10 条 B 行 + `phbkf10_cpbd` 的 §10-2 双入口条目。
    # 合计 28 + 11 + 7 = 46 = 45 条 VERIFIED + 1 条双入口 —— 多出来的那 1 就是 §10-2 记的例外。
    kinds = {"products": 0, "pb_products": 0, "method": 0}
    for cmd in _cmds_by_status("VERIFIED"):
        for hit in _entries_for(cmd):
            kinds[hit.split(":", 1)[0]] += 1
    assert kinds == {"products": 28, "pb_products": 11, "method": 7}, kinds
    assert sum(kinds.values()) == EXPECT_VERIFIED + len(_DOUBLE_ENTRY)


def test_named_methods_exist_on_client():
    """7 条"主入口=具名方法"的命令，方法必须真在 `Client` 上且可调用。"""
    cls = getattr(tdxdata, "Client")          # 不实例化（gate 第 7 条：测试里不写 Client( ）
    for cmd, method in sorted(NAMED_METHODS.items()):
        assert callable(getattr(cls, method, None)), "%s → Client.%s 不存在" % (cmd, method)
        # 这 7 条只走具名方法，不许再进两张产品表（否则就是双主入口）
        assert cmd not in _product_cmds() and cmd not in _pb_cmds(), cmd


# ── 3. 可追溯：ctl 必须还是当时实测的那个 ──────────────────────────────────
def test_verified_ctl_matches_ctl_map():
    """registry 的 `ctl_verified` == 合并后 `ctl_map.json[cmd].ctl`（溯源不许漂）。"""
    ctl_map = _load(_CTL_MAP)["commands"]
    bad = []
    for cmd in _cmds_by_status("VERIFIED"):
        rec = ctl_map.get(cmd)
        if rec is None:
            bad.append("%s 不在 ctl_map.json 里" % cmd)
            continue
        want = _targets()
        raw = next(k for k in want if _norm(k) == cmd)
        if rec.get("ctl") != want[raw].get("ctl_verified"):
            bad.append("%s: ctl_map=%r ≠ registry.ctl_verified=%r"
                       % (cmd, rec.get("ctl"), want[raw].get("ctl_verified")))
    assert not bad, "ctl 溯源对不上：\n  " + "\n  ".join(bad)


# ── 4. CHANNEL_OK / DEAD 不是产品 ──────────────────────────────────────────
def test_channel_ok_is_not_a_product():
    """13 条 CHANNEL_OK：在 `channel_ok.json` 里、**不在**任何产品表里。"""
    co = _cmds_by_status("CHANNEL_OK")
    book = _load(_CHANNEL_OK)["commands"]
    assert set(co) == set(book), (
        "registry 的 13 条与 catalog/channel_ok.json 不一致：多 %s / 少 %s"
        % (sorted(set(co) - set(book)), sorted(set(book) - set(co))))
    leaked = [c for c in co if c in _product_cmds() or c in _pb_cmds()]
    assert not leaked, "CHANNEL_OK 混进了产品表（它们只是通道通，不是产品）：%s" % leaked
    for cmd in co:
        assert ctlmap.status(cmd) == "channel_ok", (cmd, ctlmap.status(cmd))
        assert ctlmap.ctl_for(cmd) is not None, cmd     # `call_cmd` 要查得到 ctl


def test_dead_is_not_a_product():
    """3 条 DEAD：`tier_for`/`status` 都是 dead，且不在产品表里。"""
    dead = _cmds_by_status("DEAD")
    leaked = [c for c in dead if c in _product_cmds() or c in _pb_cmds()]
    assert not leaked, "DEAD 命令混进了产品表：%s" % leaked
    for cmd in dead:
        assert ctlmap.tier_for(cmd) == "dead", (cmd, ctlmap.tier_for(cmd))
        assert ctlmap.status(cmd) == "dead", (cmd, ctlmap.status(cmd))
        assert ctlmap.ctl_for(cmd) is not None, cmd


# ── 5. 溯源证据文件本身不许被改（红线 7） ──────────────────────────────────
def test_registry_file_is_preserved_verbatim():
    """`research/unlocked/registry.json` 是**冻结证据**：61 条 + meta 都在，不许被"顺手清理"。"""
    doc = _load(_REGISTRY)
    assert set(doc) >= {"meta", "targets"}
    assert doc["meta"]["target_count"] == EXPECT_TOTAL
    assert "unlock" in doc["meta"]["branch"]


def test_dead_entries_carry_replacement_hint():
    """unlock 合入的 3 条 DEAD 必须带 `替代` 字段（T12 的 `_check_dead_cmd` 读它拼消息）。"""
    dead = _load(_DEAD)
    alts = {k: v.get("替代") for k, v in dead.items() if isinstance(v, dict) and v.get("替代")}
    assert set(alts) == {
        "CWServ.ph_tdxdatacenter_tfp",
        "CWServ.ph_tdxdatacenter_cgfx",
        "HQServ.hq_nlp_outer_live",
    }, sorted(alts)
    assert "tfp_v2_" in alts["CWServ.ph_tdxdatacenter_tfp"]
    assert "cgfx_" in alts["CWServ.ph_tdxdatacenter_cgfx"]
    assert "hq_nlp_app_hundred_high" in alts["HQServ.hq_nlp_outer_live"]
