# -*- coding: utf-8 -*-
"""v0.4 新增 10 条 PB / 非表格 / JSON 卡片产品（`unlock/unsolved-20261221` 的 B 行）的契约。

为什么单独一个文件
==================
`pb_products` 从 40 → 50，新增的 10 条同样来自真机实测。它们和表格产品有三处不同：

* `params` 是**字面量**（不是占位符模板）：protobuf 用 `"Base64:..."` 字符串、
  bare 通道用裸 JSON list / dict —— 形状错一个就发包错、服务端只回 `{}`；
* bare 通道（`hq_nlp_db` / `FXT` / `hq_nlp_abnormal_gold` / `hq_nlp_app_peg` /
  `hq_nlp_app_gxd` / `SymbolFinder`）必须**裸发**，`body_of` 里不许出现 `Params`；
* 键名有服务端拼写（`sortTpye`）与大小写（`Code/Market/BeginDate/EndDate`），
  **不许"顺手修正"** —— 改了就对不上服务端的反序列化。

期望值出处：`docs/productization-mapping-v0.4.md` §2（§3 表 B 行）。

纯离线：只读 JSON / 只调 `ctlmap` 与 `session.body_of` 的纯函数。
"""
from __future__ import annotations

import base64
import json
import os

from tdxdata import domains
from tdxdata._engine import ctlmap
from tdxdata._engine import session as S

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PRODUCTS = os.path.join(_ROOT, "tdxdata", "data", "products.json")
_CTL_MAP = os.path.join(_ROOT, "tdxdata", "_engine", "catalog", "ctl_map.json")

#: 10 条新增 pb_products：`产品名 → (cmd, ctl, params, domain)`，**逐字**取自 §3 表 B 行。
#: 出处：docs/productization-mapping-v0.4.md §2 第 3/13/14/28/38/39/40/41/42/44 行。
NEW_PB = {
    "pb_sysinfo": ("HQServ.PBSYSINFO", 18,
                   "Base64:CgUKA0dCSxICGgY5MjAwOTE=", "行情"),
    "pb_gptips": ("HQServ.PBGPTips", 17,
                  "Base64:CgUKA0dCSxICGgY5MjAwOTE=", "行情"),
    "pb_moregpdata": ("HQServ.PBMoreGPData", 21,
                      "Base64:CgUKA0dCSxABGgY4ODEwMDYgBw==", "行情"),
    "pb_deepwarn": ("HQServ.PBDeepWarn", 19,
                    "Base64:CgIoABAAGP///////////wEgASgBMgBIAA==", "行情"),
    "pb_hq_nlp_db": ("HQServ.hq_nlp_db", 18,
                     [{"ReqId": "2000", "Code": "510050", "FundType": "0",
                       "Index": "0", "Num": "1000", "Sort": "0", "Desc": "0",
                       "modname": "module_valuation.dll"}], "行情"),
    "pb_fxt": ("HQServ.FXT", 12,
               {"Code": "600519", "Setcode": 1, "Period": 0, "WantNum": 20}, "行情"),
    "pb_hq_nlp_abnormal_gold": ("HQServ.hq_nlp_abnormal_gold", 29,
                                [{"ReqId": "2044", "sortTpye": "38", "sort": "1",
                                  "page": "0", "pageSize": "40",
                                  "modname": "mod_abnormal_gold64.dll"}], "行情"),
    "pb_app_peg": ("HQServ.hq_nlp_app_peg", 23,
                   [{"ReqId": "200316", "safeScore": "60", "Page": "0",
                     "PageSize": "20", "SortType": "1", "Desc": "1",
                     "modname": "mod_peg.dll"}], "行情"),
    "pb_app_gxd": ("HQServ.hq_nlp_app_gxd", 23,
                   [{"ReqId": "2000", "BeginDate": "2026-05-01",
                     "EndDate": "2026-12-21", "Code": "600519", "Market": 1,
                     "modname": "mod_gxd.dll"}], "行情"),
    "pb_symbolfinder": ("HQServ.SymbolFinder", 21,
                        {"CodePrefix": "6005", "Offset": 0, "MaxCount": 10,
                         "HaveAB": 1, "HaveQH": 0, "HaveHK": 0, "HaveUS": 0,
                         "HaveAllOther": 0}, "行情"),
}

#: 4 条 protobuf 直发（`"Base64:..."`）：`产品名 → 解码后的 hex`（与 §3 表逐字节一致）。
PB_PROTO_HEX = {
    "pb_sysinfo": "0a050a0347424b12021a06393230303931",
    "pb_gptips": "0a050a0347424b12021a06393230303931",
    "pb_moregpdata": "0a050a0347424b10011a063838313030362007",
    "pb_deepwarn": "0a022800100018ffffffffffffffffff012001280132004800",
}

#: 6 条 bare JSON 通道。
PB_BARE = ("pb_hq_nlp_db", "pb_fxt", "pb_hq_nlp_abnormal_gold",
           "pb_app_peg", "pb_app_gxd", "pb_symbolfinder")

#: 允许出现的条目字段：4 个必填 + `note`（只给与表格产品同 cmd 的双入口那条）。
_ALLOWED_FIELDS = {"cmd", "ctl", "params", "domain", "note"}


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _pb_products() -> dict:
    return _load(_PRODUCTS)["pb_products"]


def _products() -> dict:
    return _load(_PRODUCTS)["products"]


def _commands() -> dict:
    return _load(_CTL_MAP)["commands"]


# ── 1. 条数与逐条内容 ──────────────────────────────────────────────────────
def test_meta_and_counts():
    payload = _load(_PRODUCTS)
    assert len(payload["pb_products"]) == 50, (
        "pb_products 应为 50 = 40 + 10（见 docs/productization-mapping-v0.4.md 对账）")
    assert payload["_meta"]["PB_PRODUCTS"] == 50
    assert len(payload["products"]) == 525


def test_every_new_pb_product_is_exactly_as_specified():
    """10 条的 cmd/ctl/params/domain 逐条相等（不是"包含"）。"""
    pb = _pb_products()
    bad = []
    for name, (cmd, ctl, params, domain) in sorted(NEW_PB.items()):
        spec = pb.get(name)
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
    assert not bad, "新增 PB 产品的规格与 §3 表不一致：\n  " + "\n  ".join(bad)


def test_new_pb_field_whitelist():
    """新增 10 条只有 4 个必填键；`note` 只给双入口那条 `phbkf10_cpbd`（旧条）。"""
    pb = _pb_products()
    bad = []
    with_note = []
    for name, spec in pb.items():
        extra = set(spec) - _ALLOWED_FIELDS
        if extra:
            bad.append("%s 多了字段 %s" % (name, sorted(extra)))
        missing = {"cmd", "ctl", "params", "domain"} - set(spec)
        if missing:
            bad.append("%s 缺字段 %s" % (name, sorted(missing)))
        if "note" in spec:
            with_note.append(name)
        if name in NEW_PB and set(spec) - {"cmd", "ctl", "params", "domain"}:
            bad.append("%s 新增条目多了非必填字段 %s"
                       % (name, sorted(set(spec) - {"cmd", "ctl", "params", "domain"})))
    assert not bad, bad
    assert with_note == ["phbkf10_cpbd"], with_note


def test_every_pb_product_has_a_domain():
    """50 条全部必填 `domain`，且是 `domains.DOMAINS` 里的合法域。"""
    pb = _pb_products()
    missing = sorted(n for n, spec in pb.items() if not spec.get("domain"))
    assert not missing, "pb_products 缺 domain：%s" % missing
    unknown = sorted({spec["domain"] for spec in pb.values()} - set(domains.DOMAINS))
    assert not unknown, "pb_products 出现未知域：%s" % unknown
    bad = [(n, pb[n]["domain"], domains.domain_of(pb[n]["cmd"]))
           for n in NEW_PB
           if pb[n]["domain"] != domains.domain_of(pb[n]["cmd"])]
    assert not bad, "PB 产品 domain 与 domains.domain_of() 不一致：%s" % bad


# ── 2. ctl 与 ctl_map 一致 ────────────────────────────────────────────────
def test_pb_ctl_matches_ctl_map():
    cmds = _commands()
    bad = [(n, spec["cmd"], spec["ctl"], cmds.get(spec["cmd"], {}).get("ctl"))
           for n, spec in _pb_products().items()
           if n in NEW_PB and cmds.get(spec["cmd"], {}).get("ctl") != spec["ctl"]]
    assert not bad, "PB 产品 ctl 与 ctl_map 不一致：%s" % bad
    missing = [NEW_PB[n][0] for n in NEW_PB if NEW_PB[n][0] not in cmds]
    assert not missing, "PB 产品命令不在 ctl_map：%s" % missing


# ── 3. 参数形状：protobuf 是 Base64 字符串、bare 是裸 JSON ──────────────────
def test_protobuf_params_are_base64_strings_with_exact_bytes():
    """4 条 protobuf：`params` 必须是 `"Base64:..."` 字符串，解码后的字节逐字节相等。"""
    pb = _pb_products()
    for name, want_hex in sorted(PB_PROTO_HEX.items()):
        payload = pb[name]["params"]
        assert isinstance(payload, str) and payload.startswith("Base64:"), (
            "%s 的 params 应是 Base64 字符串，实际 %r" % (name, payload))
        raw = base64.b64decode(payload[7:])
        assert raw.hex() == want_hex, "%s 解码字节不对：%s ≠ %s" % (
            name, raw.hex(), want_hex)


def test_bare_params_stay_literal_json_shapes():
    """6 条 bare：`params` 是**字面量**（4 条 list[dict]、2 条 dict），不带占位符。"""
    pb = _pb_products()
    shapes = {n: type(pb[n]["params"]).__name__ for n in PB_BARE}
    assert shapes == {
        "pb_hq_nlp_db": "list", "pb_fxt": "dict",
        "pb_hq_nlp_abnormal_gold": "list", "pb_app_peg": "list",
        "pb_app_gxd": "list", "pb_symbolfinder": "dict",
    }, shapes
    for name in PB_BARE:
        text = json.dumps(pb[name]["params"], ensure_ascii=False)
        assert "@" not in text and "#" not in text, (
            "%s 的 bare 参数应为字面量，不能带占位符：%s" % (name, text))


def test_bare_keys_keep_server_spelling_and_case():
    """`sortTpye` 是服务端拼写、`app_gxd` 键名大写 —— 不许"修正"。"""
    pb = _pb_products()
    gold = pb["pb_hq_nlp_abnormal_gold"]["params"][0]
    assert "sortTpye" in gold and "sortType" not in gold, sorted(gold)
    assert gold["sortTpye"] == "38"
    gxd = pb["pb_app_gxd"]["params"][0]
    for key in ("BeginDate", "EndDate", "Code", "Market"):
        assert key in gxd, (key, sorted(gxd))
    assert gxd["Market"] == 1 and isinstance(gxd["Market"], int)
    # `FXT` / `SymbolFinder` 的整型槽位也不能变成字符串
    fxt = pb["pb_fxt"]["params"]
    assert fxt["Setcode"] == 1 and isinstance(fxt["Setcode"], int)
    assert fxt["Period"] == 0 and isinstance(fxt["Period"], int)
    sf = pb["pb_symbolfinder"]["params"]
    assert sf["Offset"] == 0 and isinstance(sf["Offset"], int)
    assert sf["HaveAB"] == 1 and sf["HaveQH"] == 0


# ── 4. 形态：bare 真的裸发 / base 不裸发 ────────────────────────────────────
def test_bare_pb_commands_send_bare_body():
    """6 条 bare：`ctl_map.form_for` 是 `bare`，`body_of` 裸发（没有 `Params` 外壳）。"""
    for name in PB_BARE:
        cmd, _ctl, params, _dom = NEW_PB[name]
        assert ctlmap.form_for(cmd) == "bare", (cmd, ctlmap.form_for(cmd))
        body = S.body_of(cmd, params)
        assert b"Params" not in body, "%s（%s）不该包 Params：%r" % (name, cmd, body)
        assert json.loads(body) == params, (name, body)


def test_protobuf_commands_are_base_form():
    """4 条 protobuf 走 base（二进制塞进 `Params` 字段），不是 bare/call。"""
    for name in PB_PROTO_HEX:
        cmd = NEW_PB[name][0]
        assert ctlmap.form_for(cmd) == "base", (cmd, ctlmap.form_for(cmd))


# ── 5. 双入口（§10-2）与清单可达 ────────────────────────────────────────────
def test_phbkf10_cpbd_dual_entry_is_deliberate():
    """`phbkf10_cpbd` 在 products（00105 筹码变动榜）与 pb_products（00104 原通道）各一条。"""
    products = _products()
    pb = _pb_products()
    assert "bkf10_cpbd" in products and "phbkf10_cpbd" in pb
    assert products["bkf10_cpbd"]["params"][0] == "00105"
    assert pb["phbkf10_cpbd"]["params"][0] == "00104"
    assert products["bkf10_cpbd"]["cmd"] == pb["phbkf10_cpbd"]["cmd"] == "CWServ.phbkf10_cpbd"
    note = pb["phbkf10_cpbd"]["note"]
    assert "00104" in note and "00105" in note and 'get("bkf10_cpbd")' in note, note


def test_new_pb_names_and_cmds_do_not_collide_with_table_products():
    """除 §10-2 的 `phbkf10_cpbd` 外，PB 产品名不得与表格产品重名、命令不得重 cmd。"""
    products = _products()
    pb = _pb_products()
    assert not (set(pb) & set(products)), sorted(set(pb) & set(products))
    product_cmds = {spec["cmd"] for spec in products.values()}
    shared = sorted(n for n, spec in pb.items() if spec["cmd"] in product_cmds)
    assert shared == ["phbkf10_cpbd"], shared
    for name in NEW_PB:
        assert name.startswith("pb_"), name


def test_new_pb_products_are_listable_through_the_catalog_cache():
    """10 条在 `Client.pb_products()` 的过滤口径下可达（共享缓存），且域都是"行情"。"""
    from tdxdata import client as CL

    cat = CL._catalog()
    names = set(cat["pb_products"])
    missing = sorted(set(NEW_PB) - names)
    assert not missing, missing
    assert len(cat["pb_products"]) == 50
    by_domain = {n: cat["pb_products"][n]["domain"] for n in NEW_PB}
    assert set(by_domain.values()) == {"行情"}, by_domain
