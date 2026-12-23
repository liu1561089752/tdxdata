# -*- coding: utf-8 -*-
"""v0.4 新增 23 条表格产品（`unlock/unsolved-20261221` 的 P 行）的结构契约。

为什么单独一个文件
==================
`products.json` 从 502 → 525，新增的 23 条来自另一条分支的**真机实测**。
它们的 `cmd` / `ctl` / `params` / `domain` 不是"差不多就行"的配置：
`ctl` 错一个数只回空包、`params` 把基金码写成 `@code@` 会**静默查错标的**、
`domain` 与 `domains.domain_of()` 漂了 README 的域统计就错。
所以把这些**逐条钉死**（期望值 + 出处：`docs/productization-mapping-v0.4.md` §2）。

纯离线：只读 JSON / 只调 `ctlmap` 与 `session.body_of` 的纯函数。
"""
from __future__ import annotations

import json
import os
import re

from tdxdata import domains
from tdxdata._engine import ctlmap
from tdxdata._engine import session as S

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PRODUCTS = os.path.join(_ROOT, "tdxdata", "data", "products.json")
_CTL_MAP = os.path.join(_ROOT, "tdxdata", "_engine", "catalog", "ctl_map.json")

#: 23 条新增产品：`产品名 → (cmd, ctl, params, domain)`，**逐字**取自 §3 表 P 行。
#: 出处：docs/productization-mapping-v0.4.md §2 第 4/5/8/11/12/15/16/17/18/19/20/21/22/23/25/31~37/43 行。
NEW_PRODUCTS = {
    "tdx_vote": ("CWServ.tdx_vote", 17,
                 {"action": "vote_get", "ids": ["@code@"], "uid": "", "type": 1}, "资讯与AI"),
    "agf10_rdtc_bkztdb": ("CWServ.ph_agf10_rdtc_bkztdb", 29,
                          ["001", "@code@", "", "", 0], "板块与行业"),
    "tjcb_sy": ("CWServ.ph_tdxdatacenter_tjcb_sy", 33, ["00101", "1"], "其他"),
    "gzzc_ggxq_gzzt": ("CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt", 40,
                       ["@code@", "1"], "估值"),
    "queryCardInfoContainPB": ("DataAggregation.queryCardInfoContainPB", 40,
                               [{"cardId": "HEAR_MESSAGE_CARD"}], "其他"),
    "bkf10_cpbd": ("CWServ.phbkf10_cpbd", 21, ["00105", "881001", "1"], "F10与个股资料"),
    "gzzc_ggxq_gzzs": ("CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzs", 40,
                       ["@code@", "3Y", "1"], "估值"),
    "queryBigDataEffect": ("DataAggregation.queryBigDataEffect", 36,
                           [{"year": 2025, "timetype": "3"}], "其他"),
    "cb_tjcb": ("CWServ.ph_tdxdatacenter_cb_tjcb", 33, ["001", "@code@", ""], "财报"),
    "dzjy_kzzxq": ("CWServ.ph_tdxdatacenter_dzjy_kzzxq", 36,
                   ["002", "@code@", "0", 0, 0], "新股与再融资"),
    "agf10_gzfx": ("CWServ.ph_agf10_gzfx", 22, ["@code@", "1Y", "PE"], "F10与个股资料"),
    "zt_lhb_sy_yzxq": ("CWServ.ph_zt_lhb_sy_yzxq", 26,
                       ["00402", "", "", "", ""], "龙虎榜与两融"),
    "tjcb_cwfx_cwbhqs": ("CWServ.ph_tdxdatacenter_tjcb_cwfx_cwbhqs", 42,
                         ["00101", "@code@", "#date#"], "其他"),
    "tjcb_zyyw": ("CWServ.ph_tdxdatacenter_tjcb_zyyw", 35,
                  ["00101", "@code@", "#date#"], "其他"),
    "agf10_slsqy": ("CWServ.ph_agf10_slsqy", 23, ["@code@"], "F10与个股资料"),
    "jjf10_cwxqy": ("CWServ.ph_jjf10_cwxqy", 23, ["zyzb", "510050"], "基金与ETF"),
    "jjf10_ccxqy": ("CWServ.ph_jjf10_ccxqy", 23,
                    ["zcpzb", "510050", "", 0, 0], "基金与ETF"),
    "jjf10_bxxqy": ("CWServ.ph_jjf10_bxxqy", 23, ["lsjzb", "510050", 1], "基金与ETF"),
    "jjf10_reits": ("CWServ.ph_jjf10_reits", 23, ["xmgs", "508000"], "基金与ETF"),
    "jjf10_v2_cc": ("CWServ.ph_jjf10_v2_cc", 23,
                    ["007", "510050", "", 0, 0], "基金与ETF"),
    "jjf10_jjgszy": ("CWServ.ph_jjf10_jjgszy", 24, ["001", "510050", 0], "基金与ETF"),
    "agf10_cw_zyzbxqy": ("CWServ.ph_agf10_cw_zyzbxqy", 28,
                         ["@jgid@", "", ""], "财报"),
    "jjf10_xsjj": ("CWServ.ph_jjf10_xsjj", 22, ["510050"], "基金与ETF"),
}

#: 允许出现的条目字段：4 个必填 + `source`（只给带辅助 id 的条目）。
_ALLOWED_FIELDS = {"cmd", "ctl", "params", "domain", "source"}

#: 占位符规则：只允许 `ctlmap.PLACEHOLDER` ∪ `DATE_PLACEHOLDER`（`{{...}}` 本批没有）。
_TOKEN = re.compile(r"#[A-Za-z0-9_]+#|@[A-Za-z0-9_]+[@#]|\{\{[^{}]*\}\}")


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _products() -> dict:
    return _load(_PRODUCTS)["products"]


def _commands() -> dict:
    return _load(_CTL_MAP)["commands"]


# ── 1. 条数与逐条内容 ──────────────────────────────────────────────────────
def test_meta_and_counts():
    payload = _load(_PRODUCTS)
    assert len(payload["products"]) == 525, (
        "products 应为 525 = 502 + 23（见 docs/productization-mapping-v0.4.md 对账）")
    assert payload["_meta"]["PRODUCTS"] == 525
    assert len(payload["pb_products"]) == 50
    assert payload["_meta"]["PB_PRODUCTS"] == 50
    stats = payload["_meta"]["域统计"]
    assert sum(stats.values()) == 525, stats


def test_every_new_product_is_exactly_as_specified():
    """23 条的 cmd/ctl/params/domain 逐条相等（不是"包含"）。"""
    products = _products()
    bad = []
    for name, (cmd, ctl, params, domain) in sorted(NEW_PRODUCTS.items()):
        spec = products.get(name)
        if spec is None:
            bad.append("%s 缺失" % name)
            continue
        if spec.get("cmd") != cmd:
            bad.append("%s: cmd=%r ≠ %r" % (name, spec.get("cmd"), cmd))
        if spec.get("ctl") != ctl:
            bad.append("%s: ctl=%r ≠ %r" % (name, spec.get("ctl"), ctl))
        if spec.get("params") != params:
            bad.append("%s: params=%r ≠ %r" % (name, spec.get("params"), params))
        if spec.get("domain") != domain:
            bad.append("%s: domain=%r ≠ %r" % (name, spec.get("domain"), domain))
    assert not bad, "新增产品的规格与 §3 表不一致：\n  " + "\n  ".join(bad)


def test_new_products_field_whitelist():
    """只允许 4 个必填键（`source` 例外，且只有带辅助 id 的那 1 条有）。"""
    products = _products()
    bad = []
    with_source = []
    for name in NEW_PRODUCTS:
        spec = products[name]
        extra = set(spec) - _ALLOWED_FIELDS
        if extra:
            bad.append("%s 多了字段 %s" % (name, sorted(extra)))
        missing = {"cmd", "ctl", "params", "domain"} - set(spec)
        if missing:
            bad.append("%s 缺字段 %s" % (name, sorted(missing)))
        if "source" in spec:
            with_source.append(name)
    assert not bad, bad
    assert with_source == ["agf10_cw_zyzbxqy"], with_source


def test_source_metadata_points_at_a_real_command():
    """`source` 必须可复核：`cmd` 在 ctl_map 里、`ctl` 与之一致、`how` 写清取哪一列。"""
    src = _products()["agf10_cw_zyzbxqy"]["source"]
    assert set(src) == {"cmd", "ctl", "how", "missing"}, sorted(src)
    cmds = _commands()
    assert src["cmd"] in cmds, src["cmd"]
    assert cmds[src["cmd"]]["ctl"] == src["ctl"] == 22
    assert "zxts" in src["how"] and "第 3 列" in src["how"], src["how"]
    assert src["missing"] == "ParamError"


# ── 2. ctl / domain 与唯一真相源一致 ───────────────────────────────────────
def test_ctl_matches_ctl_map():
    cmds = _commands()
    bad = [(n, spec["cmd"], spec["ctl"], cmds.get(spec["cmd"], {}).get("ctl"))
           for n, spec in _products().items()
           if n in NEW_PRODUCTS and cmds.get(spec["cmd"], {}).get("ctl") != spec["ctl"]]
    assert not bad, "产品 ctl 与 ctl_map 不一致：%s" % bad


def test_domain_matches_domain_of():
    products = _products()
    bad = [(n, products[n]["domain"], domains.domain_of(products[n]["cmd"]))
           for n in NEW_PRODUCTS
           if products[n]["domain"] != domains.domain_of(products[n]["cmd"])]
    assert not bad, "domain 字段与 domains.domain_of() 不一致：%s" % bad
    stats = _load(_PRODUCTS)["_meta"]["域统计"]
    counted = {}
    for spec in products.values():
        counted[spec["domain"]] = counted.get(spec["domain"], 0) + 1
    assert stats == {k: counted[k] for k in domains.DOMAINS if k in counted}, stats


# ── 3. 占位符与类型铁律 ────────────────────────────────────────────────────
def test_placeholders_are_registered_and_no_residue_after_fill():
    """占位符只许是注册过的那些；`ctlmap.fill()` 之后不许残留。"""
    allowed = set(ctlmap.PLACEHOLDER) | set(ctlmap.DATE_PLACEHOLDER)
    bad_tok, residue = [], []
    for name, (cmd, _ctl, params, _dom) in NEW_PRODUCTS.items():
        text = json.dumps(params, ensure_ascii=False)
        toks = set(_TOKEN.findall(text))
        if toks - allowed:
            bad_tok.append((name, sorted(toks - allowed)))
        filled = ctlmap.fill(params, code="600519", date="2026-10-30")
        left = set(_TOKEN.findall(json.dumps(filled, ensure_ascii=False)))
        if left:
            residue.append((name, sorted(left)))
    assert not bad_tok, "出现了未注册的占位符：%s" % bad_tok
    assert not residue, "fill() 后仍残留占位符：%s" % residue


def test_fund_and_board_codes_stay_literal():
    """基金码 / 板块码 / 子模式码**必须是字面量** —— 写成 `@code@` 会静默查错标的。"""
    products = _products()
    for name in ("jjf10_cwxqy", "jjf10_ccxqy", "jjf10_bxxqy", "jjf10_reits",
                 "jjf10_v2_cc", "jjf10_jjgszy", "jjf10_xsjj"):
        text = json.dumps(products[name]["params"], ensure_ascii=False)
        assert "@code@" not in text, "%s 把基金码写成了 @code@：%s" % (name, text)
        assert ("510050" in text) or ("508000" in text), (name, text)
    assert products["bkf10_cpbd"]["params"][:2] == ["00105", "881001"]


def test_int_and_str_slots_are_not_swapped():
    """`0`（int）与 `"0"`（str）不能互换：`dzjy_kzzxq` 第 3 参是 `"0"`、第 4/5 参是 `0`。"""
    params = _products()["dzjy_kzzxq"]["params"]
    assert params[2] == "0" and isinstance(params[2], str)
    assert params[3] == 0 and isinstance(params[3], int)
    assert params[4] == 0 and isinstance(params[4], int)
    # `queryBigDataEffect` 的 `year` 必须是 int（字符串会失败）
    qbe = _products()["queryBigDataEffect"]["params"][0]
    assert qbe["year"] == 2025 and isinstance(qbe["year"], int)
    assert isinstance(qbe["timetype"], str)


# ── 4. 形态：bare 三条 / call 标注 ─────────────────────────────────────────
def test_bare_products_really_send_bare_body():
    """3 条 `bare`（`tdx_vote` / `queryCardInfoContainPB` / `queryBigDataEffect`）：
    `body_of` 必须**不包 `Params`**（包了服务端只回空 / `{}`）。"""
    for name in ("tdx_vote", "queryCardInfoContainPB", "queryBigDataEffect"):
        cmd = NEW_PRODUCTS[name][0]
        sample = [{"k": "v"}]
        got = json.loads(S.body_of(cmd, sample))
        assert got == sample, "%s（%s）应裸发，实际 %r" % (name, cmd, got)
        assert b"Params" not in S.body_of(cmd, sample)


def test_call_form_products_carry_the_catalog_annotation():
    """`form=call` 的产品在目录里要标 `call`；`agf10_rdtc_bkztdb` 还有实测证据（会真发 call）。

    `dzjy_kzzxq` 例外（QA 复核，2026-12-23）：unlock 实测 args_final 是 `{"Params":…}`（base）
    并且出了 8×N 行 —— 目录原标 `call` 只有 tap JS 单源、没有实测证据，现按证据改成 `base`
    （`form_measured.json` 仍 21 条不动，行为零变化：`body_of` 走 `CWServ.` 前缀规则本来发 base）。
    """
    cmd = "CWServ.ph_agf10_rdtc_bkztdb"
    assert ctlmap.form_for(cmd) == "call" and ctlmap.form_measured_for(cmd) == "call"
    got = json.loads(S.body_of(cmd, ["001", "603028", "", "", 0]))
    assert got["CallName"] == "ph_agf10_rdtc_bkztdb", got

    cmd = "CWServ.ph_tdxdatacenter_dzjy_kzzxq"
    assert ctlmap.form_for(cmd) == "base", ctlmap.form_for(cmd)
    assert ctlmap.form_measured_for(cmd) is None
    sent = json.loads(S.body_of(cmd, ["002", "123076", "0", 0, 0]))
    assert "CallName" not in sent and sent["Params"] == ["002", "123076", "0", 0, 0], sent


def test_new_products_are_listable_through_the_catalog_cache():
    """`products.json` 的 23 条在 `Client.products()` 的过滤口径下可达（共享缓存）。"""
    from tdxdata import client as CL

    cat = CL._catalog()
    names = set(cat["products"])
    missing = sorted(set(NEW_PRODUCTS) - names)
    assert not missing, missing
    by_domain = {n: cat["products"][n]["domain"] for n in NEW_PRODUCTS}
    assert by_domain["jjf10_xsjj"] == "基金与ETF" and by_domain["tdx_vote"] == "资讯与AI"
