# -*- coding: utf-8 -*-
r"""v0.4.0 独立 QA 验收（不照抄工程师自测，纯离线、零真实网络）。

覆盖重点（QA 独立视角）
======================
1. 0.4.0 计数钉死：products 525 / pb_products 50 / ctl_map 802 / verified 546 /
   verified_rows 422 / dead 39 / channel_ok 13 / registry 45-13-3；
2. 新增 23 条表格产品与 10 条 PB/bare 产品的 **get() 参数填充 / 请求形态**，
   含 `@jgid@` 缺失本地 `ParamError`、基金码/板块码字面量、int 槽不被字符串化；
3. 多结果集：`session.parse()` 主表选择 / 全空行过滤 / 列并集留痕；
   `jjf10_xsjj` 经 `get()` 可拿主表；`hq_nlp_db` / `hq_nlp_abnormal_gold` 经
   `call_pb()` 保留 2 个 ResultSet；
4. `pb_raw`（`HQServ.PBSample`）：`build_body()` / `body_of()` 抛 `ProtocolError` 并指路；
   `call_cmd()` 在发请求前就抛；
5. `channel_ok` 13 条：空骨架 → `EmptyResult`（异常类不变、消息含「通道通」）、
   `allow_empty=True` 返空 Table；不在产品表；
6. DEAD 3 条旧名：发请求前 `NotSupportedError`、带替代名、0 次请求、不在产品表；
7. CLI `cmds --status` / `products --status` 过滤；
8. `import tdxdata` 的 PEP 562 懒导出：属性访问（`Client` / `capabilities` /
   `set_default_date` / `invariants`）、`dir()`、`__all__`、star import、
   `inspect.signature`、pickle、多线程首次访问；
9. 新增 10 条 PB 产品 `call_pb()` 的分派（cmd / ctl / Base64 解码 / bare 裸 JSON），
   以及 `pb_deepwarn` / `pb_moregpdata` 回包在文档口径下必须可用；
10. 当前文档里的旧数字残留（README / RELEASE）与 catalog 合并自检。

红线：本文件不出现 `Client(` / `Session(` / `AsyncClient(` 字面量（gate 第 7 条），
对象一律用 `getattr(tdxdata, "Client")` 取类 + `__new__` 构造。
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import threading

import pytest

import tdxdata
from tdxdata import cli, domains
from tdxdata._engine import ctlmap
from tdxdata._engine import pb_api as PA
from tdxdata._engine import session as session_mod

_CLS = getattr(tdxdata, "Client")
errors = tdxdata.errors

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PRODUCTS = os.path.join(_ROOT, "tdxdata", "data", "products.json")
_REGISTRY = os.path.join(_ROOT, "research", "unlocked", "registry.json")
_CHANNEL_OK = os.path.join(_ROOT, "tdxdata", "_engine", "catalog", "channel_ok.json")
_README = os.path.join(_ROOT, "README.md")
_RELEASE = os.path.join(_ROOT, "docs", "RELEASE.md")

#: 23 条新增表格产品（v0.4 unlock 合入）：产品名 → (cmd, ctl)，逐条独立钉死。
NEW_PRODUCTS = {
    "tdx_vote": ("CWServ.tdx_vote", 17),
    "agf10_rdtc_bkztdb": ("CWServ.ph_agf10_rdtc_bkztdb", 29),
    "tjcb_sy": ("CWServ.ph_tdxdatacenter_tjcb_sy", 33),
    "gzzc_ggxq_gzzt": ("CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt", 40),
    "queryCardInfoContainPB": ("DataAggregation.queryCardInfoContainPB", 40),
    "bkf10_cpbd": ("CWServ.phbkf10_cpbd", 21),
    "gzzc_ggxq_gzzs": ("CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzs", 40),
    "queryBigDataEffect": ("DataAggregation.queryBigDataEffect", 36),
    "cb_tjcb": ("CWServ.ph_tdxdatacenter_cb_tjcb", 33),
    "dzjy_kzzxq": ("CWServ.ph_tdxdatacenter_dzjy_kzzxq", 36),
    "agf10_gzfx": ("CWServ.ph_agf10_gzfx", 22),
    "zt_lhb_sy_yzxq": ("CWServ.ph_zt_lhb_sy_yzxq", 26),
    "tjcb_cwfx_cwbhqs": ("CWServ.ph_tdxdatacenter_tjcb_cwfx_cwbhqs", 42),
    "tjcb_zyyw": ("CWServ.ph_tdxdatacenter_tjcb_zyyw", 35),
    "agf10_slsqy": ("CWServ.ph_agf10_slsqy", 23),
    "jjf10_cwxqy": ("CWServ.ph_jjf10_cwxqy", 23),
    "jjf10_ccxqy": ("CWServ.ph_jjf10_ccxqy", 23),
    "jjf10_bxxqy": ("CWServ.ph_jjf10_bxxqy", 23),
    "jjf10_reits": ("CWServ.ph_jjf10_reits", 23),
    "jjf10_v2_cc": ("CWServ.ph_jjf10_v2_cc", 23),
    "jjf10_jjgszy": ("CWServ.ph_jjf10_jjgszy", 24),
    "agf10_cw_zyzbxqy": ("CWServ.ph_agf10_cw_zyzbxqy", 28),
    "jjf10_xsjj": ("CWServ.ph_jjf10_xsjj", 22),
}

#: 10 条新增 PB / bare 产品：产品名 → (cmd, ctl)。
NEW_PB = {
    "pb_sysinfo": ("HQServ.PBSYSINFO", 18),
    "pb_gptips": ("HQServ.PBGPTips", 17),
    "pb_moregpdata": ("HQServ.PBMoreGPData", 21),
    "pb_deepwarn": ("HQServ.PBDeepWarn", 19),
    "pb_hq_nlp_db": ("HQServ.hq_nlp_db", 18),
    "pb_fxt": ("HQServ.FXT", 12),
    "pb_hq_nlp_abnormal_gold": ("HQServ.hq_nlp_abnormal_gold", 29),
    "pb_app_peg": ("HQServ.hq_nlp_app_peg", 23),
    "pb_app_gxd": ("HQServ.hq_nlp_app_gxd", 23),
    "pb_symbolfinder": ("HQServ.SymbolFinder", 21),
}

#: 6 条 bare JSON 形态的 PB 产品。
PB_BARE = ("pb_hq_nlp_db", "pb_fxt", "pb_hq_nlp_abnormal_gold",
           "pb_app_peg", "pb_app_gxd", "pb_symbolfinder")

#: 3 条 unlock DEAD 旧名/备用名 → (消息必须出现的替代线索)。
DEAD_OLD = (
    ("CWServ.ph_tdxdatacenter_tfp", "tfp_v2"),
    ("CWServ.ph_tdxdatacenter_cgfx", "cgfx_"),
    ("HQServ.hq_nlp_outer_live", "hundred_high"),
)

_ONE_ROW = b'{"ResultSets":[{"ColName":["N001"],"Content":[["2026-10-30"]]}]}'
_EMPTY_RS = b'{"ResultSets":[{"ColName":["N001"],"Content":[]}]}'


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ══════════════════════════════════════════════════════════════════════════
# 离线假客户端（不建连、不触网；与仓库既有测试同一套 __new__ 风格）
# ══════════════════════════════════════════════════════════════════════════
class _FakeSession:
    host = "fake-host:7615"
    alive = True

    def __init__(self, reply=_ONE_ROW):
        self.calls = []
        self._reply = reply

    def ask(self, ctl, cmd, args, idle=4.0):
        self.calls.append((ctl, cmd, args))
        return self._reply

    def reconnect(self):
        pass

    def switch_host(self):
        pass

    def close(self):
        pass


class _FakePacer:
    limited_events = 0
    gap = 2.2

    def __init__(self):
        self.waits = 0

    def wait(self):
        self.waits += 1

    def note_ok(self):
        pass

    def note_limited(self):
        return 0.0

    def stats(self):
        return {}


def _make_client(reply=_ONE_ROW, with_products=True):
    c = _CLS.__new__(_CLS)
    c._probe_allowed = False
    c._clock_probe = False
    c._clock = None
    c._last_call = {}
    c._in_cal = False
    c._cal = {}
    c._cache = None
    c._products = {}
    c._pb_products = {}
    c._pacer = _FakePacer()
    c._sess = _FakeSession(reply)
    c._ensure_lock = threading.Lock()
    c._host = None
    c._timeout = 1.0
    c._gap = 0.0
    c._session_mod = session_mod
    if with_products:
        c._load_products()
    return c


def _sent_body(c, idx=0):
    return c._sess.calls[idx][2]


def _wire_form(cmd: str) -> str:
    """`body_of` 的**线上形态**口径：实测优先（`form_measured_for`），否则前缀规则兜底。

    注意不能拿 `ctlmap.form_for(cmd)`：它的 docstring 明说那只是目录缺省填充、
    不是实测证据（`DataAggregation.*` 在表里写 `base`、实际裸发；
    `dzjy_kzzxq` 目录标 `call`、实测 args_final 是 `{"Params":…}`）。
    """
    form = ctlmap.form_measured_for(cmd)
    if form:
        return form
    if cmd.startswith(("HQServ", "CWSearch.", "DataAggregation.")):
        return "bare"
    return "base"


def _params_of(cmd: str, body: bytes):
    """把发出的请求体还原成「参数本体」（bare 是本体；base/call 取 Params）。"""
    obj = json.loads(body.decode("utf-8"))
    form = _wire_form(cmd)
    if form == "bare":
        return obj
    assert isinstance(obj, dict) and "Params" in obj, (cmd, form, obj)
    if form == "call":
        assert obj.get("CallName") == cmd.split(".", 1)[1], (cmd, obj)
    return obj["Params"]


# ══════════════════════════════════════════════════════════════════════════
# 一、0.4.0 计数与目录对账（防漂移）
# ══════════════════════════════════════════════════════════════════════════
def test_v0_4_artifact_counts_frozen():
    """核心数字：525 / 50 / 802 / 546 / 422 / 39 / 13 / 21 与 registry 45-13-3。"""
    payload = _load(_PRODUCTS)
    assert len(payload["products"]) == 525
    assert len(payload["pb_products"]) == 50
    assert payload["_meta"]["PRODUCTS"] == 525
    assert payload["_meta"]["PB_PRODUCTS"] == 50
    assert sum(payload["_meta"]["域统计"].values()) == 525

    st = ctlmap.stats()
    assert st["total"] == 802, st
    assert st["verified"] == 546, st
    assert st["verified_rows"] == 422, st
    assert st["dead"] == 39, st
    assert st["channel_ok"] == 13, st
    assert st["form_measured"] == 21, st

    reg = _load(_REGISTRY)["targets"]
    counts = {"VERIFIED": 0, "CHANNEL_OK": 0, "DEAD": 0}
    for rec in reg.values():
        counts[rec["status"]] = counts.get(rec["status"], 0) + 1
    assert len(reg) == 61 and counts == {"VERIFIED": 45, "CHANNEL_OK": 13, "DEAD": 3}


def test_new_products_exist_match_catalog_and_domain():
    """23 条新增表格产品逐条存在、cmd/ctl 与目录一致、域与 domain_of 一致。"""
    products = _load(_PRODUCTS)["products"]
    missing = sorted(set(NEW_PRODUCTS) - set(products))
    assert not missing, "缺新增产品：%s" % missing
    bad = []
    for name, (cmd, ctl) in sorted(NEW_PRODUCTS.items()):
        spec = products[name]
        if spec.get("cmd") != cmd or spec.get("ctl") != ctl:
            bad.append((name, spec.get("cmd"), spec.get("ctl"), cmd, ctl))
        if ctlmap.ctl_for(cmd) != ctl:
            bad.append((name, "ctl_map", ctlmap.ctl_for(cmd), ctl))
        if spec.get("domain") != domains.domain_of(cmd):
            bad.append((name, "domain", spec.get("domain"), domains.domain_of(cmd)))
    assert not bad, bad


def test_new_pb_products_exist_match_catalog_and_not_collide():
    """10 条新增 PB 产品存在、ctl 对齐、参数形状合法，且不与表格产品重名。"""
    payload = _load(_PRODUCTS)
    pb = payload["pb_products"]
    missing = sorted(set(NEW_PB) - set(pb))
    assert not missing, missing
    assert not (set(NEW_PB) & set(payload["products"]))
    bad = []
    for name, (cmd, ctl) in sorted(NEW_PB.items()):
        spec = pb[name]
        if spec.get("cmd") != cmd or spec.get("ctl") != ctl:
            bad.append((name, spec.get("cmd"), spec.get("ctl"), cmd, ctl))
        if ctlmap.ctl_for(cmd) != ctl:
            bad.append((name, "ctl_map", ctlmap.ctl_for(cmd), ctl))
        params = spec.get("params")
        if not isinstance(params, (str, list, dict)):
            bad.append((name, "params-shape", type(params).__name__))
    assert not bad, bad


# ══════════════════════════════════════════════════════════════════════════
# 二、23 条新产品的 get()：参数填充、形态与返回
# ══════════════════════════════════════════════════════════════════════════
@pytest.mark.parametrize("name", sorted(NEW_PRODUCTS))
def test_get_every_new_product_sends_one_request(name):
    """每条新产品：get() 能取（缺 jgid 的那条带 jgid），发 1 次请求、ctl/cmd 正确。"""
    cmd, ctl = NEW_PRODUCTS[name]
    kw = {"code": "600519", "date": "2026-10-30"}
    if name == "agf10_cw_zyzbxqy":
        kw["jgid"] = "gssh0600519"
    c = _make_client()
    ds = c.get(name, **kw)
    assert ds.name == name and ds.table.cmd == cmd
    assert len(c._sess.calls) == 1, "%s 应恰好发 1 次，实际 %d" % (name, len(c._sess.calls))
    sent_ctl, sent_cmd, body = c._sess.calls[0]
    assert sent_cmd == cmd and sent_ctl == ctl
    # 形态与目录实测/前缀规则一致（错误形态不会报错，只会回空包 —— 必须断言）
    form = _wire_form(cmd)
    obj = json.loads(body.decode("utf-8"))
    if form == "call":
        assert obj["CallName"] == cmd.split(".", 1)[1]
        assert "Params" in obj
    elif form == "bare":
        assert not (isinstance(obj, dict) and "Params" in obj)
    else:
        assert "Params" in obj


@pytest.mark.parametrize("name,kwargs,want", [
    ("tdx_vote", {"code": "600519"},
     {"action": "vote_get", "ids": ["600519"], "uid": "", "type": 1}),
    ("agf10_rdtc_bkztdb", {"code": "600519"},
     ["001", "600519", "", "", 0]),
    ("tjcb_cwfx_cwbhqs", {"code": "600300", "date": "2026-10-30"},
     ["00101", "600300", "2026-10-30"]),
    ("jjf10_ccxqy", {"code": "600519"},
     ["zcpzb", "510050", "", 0, 0]),
    ("bkf10_cpbd", {"code": "600519"},
     ["00105", "881001", "1"]),
    ("queryBigDataEffect", {},
     [{"year": 2025, "timetype": "3"}]),
    ("agf10_gzfx", {"code": "600300"},
     ["600300", "1Y", "PE"]),
    ("jjf10_xsjj", {"code": "600519"},
     ["510050"]),
    ("agf10_cw_zyzbxqy", {"jgid": "gssh0600519"},
     ["gssh0600519", "", ""]),
])
def test_get_new_product_placeholder_fill_and_type_rules(name, kwargs, want):
    """关键填充规则：嵌套 @code@、#date#、基金码/板块码字面量、int 槽保持 int。"""
    cmd, _ctl = NEW_PRODUCTS[name]
    c = _make_client()
    c.get(name, **kwargs)
    got = _params_of(cmd, _sent_body(c))
    assert got == want, "%s 实际发出 %r ≠ 期望 %r" % (name, got, want)
    if name == "jjf10_xsjj":
        assert got == ["510050"], "基金码被 code= 改写了：%r" % (got,)
    if name == "queryBigDataEffect":
        assert isinstance(got[0]["year"], int), got


def test_get_missing_jgid_raises_local_paramerror_and_never_sends():
    """`agf10_cw_zyzbxqy` 缺辅助 id（不给/空串/空白）→ 本地 ParamError，0 次请求。"""
    for bad_kw in ({}, {"jgid": ""}, {"jgid": "   "}):
        c = _make_client()
        with pytest.raises(errors.ParamError) as ei:
            c.get("agf10_cw_zyzbxqy", **bad_kw)
        msg = str(ei.value)
        assert "@jgid@" in msg and "怎么取" in msg, msg
        assert "ph_agf10_zxts" in msg and "第 3 列" in msg, msg
        assert c._sess.calls == [], "缺参必须在发请求前拦住"
        assert c._pacer.waits == 0, "连限速闸门都不该进"


def test_get_jgid_supplied_via_kwarg_and_extra_both_work():
    """`jgid=` 与 `extra={"@jgid@": ...}` 两条传参路都能过校验并填进第 1 槽。"""
    for kwargs in ({"jgid": "gssh0600519"}, {"extra": {"@jgid@": "gssh0600519"}}):
        c = _make_client()
        c.get("agf10_cw_zyzbxqy", **kwargs)
        got = _params_of("CWServ.ph_agf10_cw_zyzbxqy", _sent_body(c))
        assert got[0] == "gssh0600519", got
        assert got[1:] == ["", ""], got


# ══════════════════════════════════════════════════════════════════════════
# 三、多结果集（主表选择 / 列并集 / 空行过滤 / PB JSON 保留）
# ══════════════════════════════════════════════════════════════════════════
def test_multi_resultset_parse_selects_primary_filters_empty_rows_and_keeps_union():
    rss = [
        {"ColName": ["T001", "T002"], "Content": []},
        {"ColName": ["N001", "N002", "N003"], "Content": [[None, None, None]]},
        {"ColDes": ["X1", "X2"], "Content": [["a", "b"], ["", None]]},
    ]
    payload = json.dumps({"ResultSets": rss}).encode()
    verdict, nrow, ncol, cols, rows, primary = session_mod.parse(payload)
    assert verdict == "PASS"
    assert nrow == 1, "整行全空的占位行必须被过滤：%r" % (rows,)
    assert cols == ["T001", "T002", "N001", "N002", "N003", "X1", "X2"], cols
    assert primary == ["X1", "X2"], "主表应选非空单元格最多的那张：%r" % (primary,)
    assert rows == [["a", "b"]], rows
    assert ncol == len(cols)


def test_multi_resultset_get_jjf10_xsjj_aligned_cols_and_union_in_provenance():
    """`jjf10_xsjj` 2 结果集：Table.cols 用主表列名（不错列），并集留在 provenance。"""
    rss = [
        {"ColName": ["T001", "T002"], "Content": []},
        {"ColName": ["N001", "N002", "N003"], "Content": [[None, None, None]]},
        {"ColDes": ["X1", "X2"], "Content": [["a", "b"]]},
    ]
    c = _make_client(json.dumps({"ResultSets": rss}).encode())
    ds = c.get("jjf10_xsjj")
    t = ds.table
    assert t.cols == ["X1", "X2"], t.cols
    assert len(t.rows) == 1 and t.rows[0]["X1"] == "a" and t.rows[0]["X2"] == "b"
    extra = t.provenance.extra
    assert extra["cols_union"] == ["T001", "T002", "N001", "N002", "N003", "X1", "X2"]
    assert extra["cols_source"] == "primary"


@pytest.mark.parametrize("name", ["pb_hq_nlp_db", "pb_hq_nlp_abnormal_gold"])
def test_bare_pb_multi_resultset_json_is_preserved(monkeypatch, name):
    """`hq_nlp_db` / `hq_nlp_abnormal_gold` 的 2 结果集 JSON 经 call_pb 原样保留。"""
    reply = json.dumps({"ResultSets": [
        {"ColName": ["N001"], "Content": [["1"]]},
        {"ColName": ["N002"], "Content": [["2"]]},
    ]}).encode()
    monkeypatch.setattr(PA, "_raw_send", lambda *a, **k: reply)
    c = _make_client()
    got = c.call_pb(name)
    assert isinstance(got, dict), type(got)
    assert len(got["ResultSets"]) == 2, got


# ══════════════════════════════════════════════════════════════════════════
# 四、pb_raw / bare 形态 / 10 条 PB 产品的 call_pb 分派与回包
# ══════════════════════════════════════════════════════════════════════════
@pytest.mark.parametrize("name", sorted(PB_BARE))
def test_bare_pb_body_is_raw_json_without_params_envelope(name):
    """6 条 bare：`body_of` 发出的就是裸 JSON（没有 `Params` 外壳），且逐值相等。"""
    cmd, _ctl = NEW_PB[name]
    params = _load(_PRODUCTS)["pb_products"][name]["params"]
    assert ctlmap.form_for(cmd) == "bare"
    body = session_mod.body_of(cmd, params)
    assert b"Params" not in body, (name, body[:120])
    assert json.loads(body) == params, name


@pytest.mark.parametrize("name", sorted(NEW_PB))
def test_call_pb_new_products_dispatch_cmd_ctl_and_args(monkeypatch, name):
    """10 条新产品 `call_pb(key)`：cmd / ctl / tries 正确，参数编码逐字节正确。"""
    recorded = {}

    def fake_call_pb(cmd, ctl=None, args=None, tries=4):
        recorded.update(cmd=cmd, ctl=ctl, args=args, tries=tries)
        return {"ok": True}

    monkeypatch.setattr(PA, "call_pb", fake_call_pb)
    c = _make_client()
    out = c.call_pb(name)
    assert out == {"ok": True}
    cmd, ctl = NEW_PB[name]
    assert recorded["cmd"] == cmd and recorded["ctl"] == ctl, recorded
    assert recorded["tries"] == 2, recorded
    params = _load(_PRODUCTS)["pb_products"][name]["params"]
    if isinstance(params, str) and params.startswith("Base64:"):
        assert recorded["args"] == base64.b64decode(params[7:])
    else:
        assert json.loads(recorded["args"]) == params
        assert not (isinstance(params, (list, dict)) and b'"Params"' in recorded["args"])


def test_pb_raw_build_body_and_body_of_raise_protocol_error_with_guidance():
    """`HQServ.PBSample`（form=pb_raw）：两条 JSON 路径都抛 ProtocolError 并指路。"""
    cmd = "HQServ.PBSample"
    assert ctlmap.form_for(cmd) == "pb_raw"
    for fn in (lambda: ctlmap.build_body(cmd, []),
               lambda: session_mod.body_of(cmd, [])):
        with pytest.raises(errors.ProtocolError) as ei:
            fn()
        msg = str(ei.value)
        assert "pb_raw" in msg, msg
        assert "call_pb()" in msg and "get_intraday_samples()" in msg, msg


def test_pb_raw_call_cmd_fails_locally_before_any_request():
    """`call_cmd("HQServ.PBSample")` 也抛 ProtocolError（不是 NotSupportedError）且 0 请求。"""
    c = _make_client()
    with pytest.raises(errors.ProtocolError):
        c.call_cmd("HQServ.PBSample")
    assert c._sess.calls == [] and c._pacer.waits == 0


def test_pb_deepwarn_base64_response_is_returned_for_decoding(monkeypatch):
    """`pb_deepwarn` 回包是 base64(protobuf)：`call_pb` 必须落 raw 字节（文档口径），
    不能抛 EmptyResult —— 否则主入口根本拿不到数据。"""
    raw = bytes.fromhex("0a022800100018ffffffffffffffffff012001280132004800")
    payload = base64.b64encode(raw)
    monkeypatch.setattr(PA, "_raw_send", lambda *a, **k: payload)
    c = _make_client()
    try:
        got = c.call_pb("pb_deepwarn")
    except errors.EmptyResult as exc:
        pytest.fail("pb_deepwarn 的 base64(protobuf) 回包被当成不可解析：%s" % exc)
    assert isinstance(got, (bytes, bytearray)), (
        "pb_deepwarn 应返回原始 base64 字节（再 b64decode + decode_any），实际 %r" % (got,))
    assert bytes(got) == payload


def test_pb_moregpdata_pipe_text_is_not_misparsed_as_protobuf(monkeypatch):
    """`pb_moregpdata` 回包是管道分隔文本：`call_pb` 应返回原始字节，不能误当 protobuf
    解成乱码 tree（`decode_any` 对可打印 ASCII 会误判为 pb）。"""
    payload = ("881006|起止日期|4|涨幅|600583|海油工程|10.42\n"
               "881006|起止日期|4|跌幅|600584|某公司|9.87\n").encode("utf-8")
    monkeypatch.setattr(PA, "_raw_send", lambda *a, **k: payload)
    c = _make_client()
    try:
        got = c.call_pb("pb_moregpdata")
    except errors.EmptyResult as exc:
        pytest.fail("pb_moregpdata 的管道文本回包不可用：%s" % exc)
    assert isinstance(got, (bytes, bytearray)), (
        "pb_moregpdata 应返回管道文本原始字节（按 | / 换行切），实际 %r" % (got,))
    assert bytes(got) == payload


# ══════════════════════════════════════════════════════════════════════════
# 五、channel_ok 13 条：空表语义 + 不是产品
# ══════════════════════════════════════════════════════════════════════════
def _channel_ok_cmds() -> list:
    return sorted(_load(_CHANNEL_OK)["commands"])


def test_channel_ok_13_status_and_not_in_products():
    cmds = _channel_ok_cmds()
    assert len(cmds) == 13
    payload = _load(_PRODUCTS)
    product_cmds = {s["cmd"] for s in payload["products"].values()}
    pb_cmds = {s["cmd"] for s in payload["pb_products"].values()}
    for cmd in cmds:
        assert ctlmap.status(cmd) == "channel_ok", (cmd, ctlmap.status(cmd))
        assert ctlmap.ctl_for(cmd) is not None, cmd
        assert cmd not in product_cmds and cmd not in pb_cmds


@pytest.mark.parametrize("cmd", _channel_ok_cmds())
def test_channel_ok_empty_response_semantics(cmd):
    """空骨架回包 → EmptyResult（异常类不变、含「通道通」）；allow_empty=True 返空表。"""
    c = _make_client(_EMPTY_RS)
    with pytest.raises(errors.EmptyResult) as ei:
        c.call_cmd(cmd)
    assert type(ei.value) is errors.EmptyResult
    msg = str(ei.value)
    assert "通道通" in msg and "不是命令不存在" in msg, msg
    assert len(c._sess.calls) == 1 and c._sess.calls[0][1] == cmd

    c2 = _make_client(_EMPTY_RS)
    t = c2.call_cmd(cmd, allow_empty=True)
    assert isinstance(t, tdxdata.Table) and t.rows == [] and t.cmd == cmd


# ══════════════════════════════════════════════════════════════════════════
# 六、DEAD 3 条旧名：发请求前抛错 + 替代名 + 0 请求
# ══════════════════════════════════════════════════════════════════════════
@pytest.mark.parametrize("cmd,alt_hint", DEAD_OLD)
def test_dead_old_names_blocked_with_alternative(cmd, alt_hint):
    assert ctlmap.status(cmd) == "dead" and ctlmap.tier_for(cmd) == "dead"
    rec = ctlmap.dead_for(cmd) or {}
    assert rec.get("替代"), "dead 记录缺替代字段：%s" % cmd
    payload = _load(_PRODUCTS)
    all_cmds = ({s["cmd"] for s in payload["products"].values()}
                | {s["cmd"] for s in payload["pb_products"].values()})
    assert cmd not in all_cmds, "%s 是 DEAD 不该进产品表" % cmd

    c = _make_client()
    with pytest.raises(errors.NotSupportedError) as ei:
        c.call_cmd(cmd)
    msg = str(ei.value)
    assert "已知替代" in msg and alt_hint in msg, msg
    assert c._sess.calls == [] and c._pacer.waits == 0, "dead 档一个字节都不许发"


# ══════════════════════════════════════════════════════════════════════════
# 七、CLI --status 过滤
# ══════════════════════════════════════════════════════════════════════════
def test_cli_cmds_status_filter(capsys):
    assert cli.main(["cmds", "--status", "channel_ok", "--limit", "0", "--json"]) == 0
    ch = json.loads(capsys.readouterr().out)
    assert len(ch) == 13 and all(it["status"] == "channel_ok" for it in ch)

    assert cli.main(["cmds", "--status", "dead", "--limit", "0", "--json"]) == 0
    dead = json.loads(capsys.readouterr().out)
    assert len(dead) == 39 and all(it["status"] == "dead" for it in dead)

    assert cli.main(["cmds", "--status", "all", "--limit", "0", "--json"]) == 0
    every = json.loads(capsys.readouterr().out)
    assert len(every) == 802


def test_cli_products_status_filter(capsys):
    payload = _load(_PRODUCTS)
    verified_expected = sum(
        1 for s in payload["products"].values()
        if ctlmap.status(s["cmd"]) == "verified")

    assert cli.main(["products", "--status", "verified", "--limit", "0", "--json"]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert len(verified) == verified_expected and all(
        it["status"] == "verified" for it in verified)
    assert "tjcb_sy" in [it["name"] for it in verified]

    assert cli.main(["products", "--status", "channel_ok", "--limit", "0", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert cli.main(["products", "--status", "dead", "--limit", "0", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert cli.main(["products", "--pb", "--status", "dead", "--limit", "0",
                     "--json"]) == 0
    assert [it["name"] for it in json.loads(capsys.readouterr().out)] == ["cwsearch"]

    assert cli.main(["products", "--pb", "--limit", "0", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 50


# ══════════════════════════════════════════════════════════════════════════
# 八、PEP 562 懒导出：属性 / dir / __all__ / star / signature / pickle / 线程
# ══════════════════════════════════════════════════════════════════════════
def _run_py(code: str) -> str:
    proc = subprocess.run([sys.executable, "-c", code], cwd=_ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, timeout=60)
    assert proc.returncode == 0, "子进程失败：\nSTDOUT:\n%s\nSTDERR:\n%s" % (
        proc.stdout, proc.stderr)
    return proc.stdout


def test_lazy_export_attributes_accessible_in_fresh_process():
    """0.3.0 可直接访问的 `tdxdata.capabilities` 等懒导出，import 后首次访问必须可用。"""
    code = "\n".join([
        "import sys",
        "import tdxdata",
        "assert 'tdxdata.client' not in sys.modules, 'import 期不应加载 client'",
        "assert 'tdxdata.capabilities' not in sys.modules, 'import 期不应加载 capabilities'",
        "caps = tdxdata.capabilities",
        "assert hasattr(caps, 'capabilities_markdown'), caps",
        "assert callable(tdxdata.set_default_date)",
        "assert tdxdata.invariants.validate is not None",
        "cls = tdxdata.Client",
        "assert cls.__name__ == 'Client'",
        "assert tdxdata.client.Client is cls",
        "assert 'tdxdata.client' in sys.modules",
        "assert len(tdxdata.CAPABILITIES) > 0",
        "assert all(hasattr(tdxdata, n) for n in tdxdata.__all__)",
        "print('OK')",
    ])
    assert "OK" in _run_py(code)


def test_dir_after_plain_import_lists_public_symbols():
    """`import tdxdata; dir(tdxdata)` 仍要能看到 0.3.0 公开属性（PEP 562 缺 __dir__ 会漏）。"""
    code = "\n".join([
        "import tdxdata",
        "names = set(dir(tdxdata))",
        "expected = {'Client', 'CAPABILITIES', 'Capability', 'invariants', "
        "'Violation', 'capabilities', 'client'}",
        "missing = sorted(expected - names)",
        "assert not missing, 'dir(tdxdata) 缺懒导出名：%s' % missing",
        "print('OK')",
    ])
    assert "OK" in _run_py(code)


def test_all_exports_are_unique_and_lazy_exports_work_with_threads_pickle_signature():
    """__all__ 无重复；star import / 多线程首次访问 / signature / pickle 均正常。"""
    assert len(tdxdata.__all__) == len(set(tdxdata.__all__))
    assert all(hasattr(tdxdata, n) for n in tdxdata.__all__)

    code = "\n".join([
        "import inspect, pickle, threading",
        "import tdxdata",
        "results = []",
        "def touch():",
        "    results.append(tdxdata.CAPABILITIES)",
        "threads = [threading.Thread(target=touch) for _ in range(8)]",
        "[t.start() for t in threads]",
        "[t.join() for t in threads]",
        "assert len(results) == 8 and len({id(x) for x in results}) == 1",
        "ns = {}",
        "exec('from tdxdata import *', ns)",
        "missing = [n for n in tdxdata.__all__ if n not in ns]",
        "assert not missing, missing",
        "sig = str(inspect.signature(tdxdata.Client.get))",
        "assert 'name' in sig and 'allow_dead' in sig, sig",
        "assert pickle.loads(pickle.dumps(tdxdata.Client)) is tdxdata.Client",
        "assert pickle.loads(pickle.dumps(tdxdata.AsyncClient)) is tdxdata.AsyncClient",
        "print('OK')",
    ])
    assert "OK" in _run_py(code)


# ══════════════════════════════════════════════════════════════════════════
# 九、文档旧数字残留 + catalog 合并自检
# ══════════════════════════════════════════════════════════════════════════
def test_readme_current_pb_channel_count_not_stale():
    """文档正文仍写 `pb_products` 40 条 → 与 0.4.0 的 50 不一致（旧数字残留）。

    2026-12 起旧正文迁到 `docs/REFERENCE.md`，所以**两份都查**（兼容新旧布局，
    断言语义不变：这句话哪份里都不许出现）。
    """
    for label, path in (("README.md", _README),
                        ("docs/REFERENCE.md", os.path.join(_ROOT, "docs", "REFERENCE.md"))):
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        assert "`pb_products` 的 40 条非表格接口" not in text, (
            "%s 的 PB 通道说明还是 0.3.0 的 40 条（应为 50）" % label)


def test_release_doc_counts_not_stale():
    """docs/RELEASE.md 参考测试数与门禁条数必须跟上 0.4.0（2036 passed / 11 条门禁）。"""
    with open(_RELEASE, encoding="utf-8", newline="") as fh:
        text = fh.read()
    assert "1926 passed" not in text, "RELEASE.md 仍写旧测试数 1926（0.4.0 收口为 2036）"
    assert "10 条门禁" not in text, "RELEASE.md 仍写 10 条门禁（gate.py 现为 11 条）"


def _ref_exists(ref: str) -> bool:
    """本地/远端是否存在该 commit 参照（`git rev-parse --verify <ref>^{commit}`）。"""
    proc = subprocess.run(["git", "rev-parse", "--verify", "%s^{commit}" % ref],
                          cwd=_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, timeout=30)
    return proc.returncode == 0


def test_merge_catalog_check_exits_zero():
    """T02 验收：`tools/merge_catalog.py --check` 必须退出 0（键不丢）。

    背景：`--check` 是「分支合并时对账」的自检，要拿旧参照分支
    `unlock/unsolved-20261221` 的 `ctl_map.json` 当 theirs。该分支已合入 main 并在
    本地/远端删除，此时没有外部参照可比 —— 那就**跳过**（而不是让全量测试常红），
    参照还在时仍严格断言退出码 0 +「未丢键」（`tools/merge_catalog.py` 的合并语义不动）。
    """
    refs = ("unlock/unsolved-20261221", "origin/unlock/unsolved-20261221")
    if not any(_ref_exists(ref) for ref in refs):
        pytest.skip("unlock/unsolved-20261221 已合入 main 并删除，无外部参照可对账；"
                    "merge_catalog --check 仅在参照分支存在时执行")
    proc = subprocess.run(
        [sys.executable, os.path.join(_ROOT, "tools", "merge_catalog.py"), "--check"],
        cwd=_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, timeout=60)
    assert proc.returncode == 0, (
        "merge_catalog --check 失败（T07b 有意移除 tjcb_sy 后未登记豁免）：\n%s"
        % (proc.stdout or "")[-800:])
    assert "未丢键" in proc.stdout, (proc.stdout or "")[-500:]
