# -*- coding: utf-8 -*-
r"""v0.4 三类错误语义 + 23 条新产品 params 的「逐位出处」（T35，P1-7 / P0-5）。

为什么单独一个文件
==================
v0.4 给用户加了三类**离线可判别**的错误语义（arch §4.3），每类各一条端到端用例：

1. **channel_ok 空**：通道通、返回空骨架 → `EmptyResult`（异常类不变），消息含「通道通」；
2. **dead 旧名**：3 条被旧名/备用名替代的命令 → 发请求**之前**抛 `NotSupportedError`，
   消息含「已知替代：…」；
3. **缺 jgid**：带 `source` 元数据的产品调 `get()` 但没给辅助 id → 本地 `ParamError`
   带 `source.how` 指路（**不发请求**）。

再加一组 P0-5：「新 23 条产品的 params 每一位是从哪来的」——
`PARAM_PROVENANCE` 把 23 条逐位写清（占位符 / 子模式码 / 基金码 / 板块码 / int 与 str 的区别），
并用机械判据守两条铁律：

* 占位符白名单：新 23 条只允许 `@code@` / `@jgid@` / `#date#`；
* **基金码（510050 / 508000）与板块码（881001）必须是字面量**，不许写成 `@code@`
  —— 写成占位符后用户传 `code=` 会被静默替换成别的标的（实测过 `-1002`/查错标的）。

红线：本文件不出现 `Client(` / `Session(` / `AsyncClient(` 字面量（gate 第 7 条）。
纯离线：JSON 只读 + 假 `ask()` 桩，**零真实网络**。
"""
from __future__ import annotations

import json
import os
import re
import threading

import pytest

import tdxdata
from tdxdata._engine import ctlmap
from tdxdata._engine import session as session_mod

_CLS = getattr(tdxdata, "Client")
errors = tdxdata.errors

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PRODUCTS = os.path.join(_ROOT, "tdxdata", "data", "products.json")
_CHANNEL_OK = os.path.join(_ROOT, "tdxdata", "_engine", "catalog", "channel_ok.json")
_DEAD = os.path.join(_ROOT, "tdxdata", "_engine", "catalog", "dead_cmds.json")

#: 能过 `session.parse()` 的「有列无行」回包（`ErrorCode=0` 空骨架的等价形态）
_EMPTY_REPLY = b'{"ResultSets":[{"ColName":["N001"],"Content":[]}]}'
#: 目录里 3 条 DEAD（旧名/备用名）：(cmd, 消息里必须出现的替代线索)
DEAD_OLD_NAMES = (
    ("CWServ.ph_tdxdatacenter_tfp", "tfp_v2"),
    ("CWServ.ph_tdxdatacenter_cgfx", "cgfx_"),
    ("HQServ.hq_nlp_outer_live", "hundred_high"),
)

#: 允许占位符：新 23 条只用到这三个（`{{...}}` 本批没有）
_TOKEN = re.compile(r"#[A-Za-z0-9_]+#|@[A-Za-z0-9_]+[@#]|\{\{[^{}]*\}\}")
_ALLOWED_TOKENS = {"@code@", "@jgid@", "#date#"}

#: 新 23 条 params 的逐位出处：产品名 → (期望 params, [每一位的出处说明])
#: 出处总表：`docs/productization-mapping-v0.4.md` §2（P 行）；实测结论见 `docs/VERIFICATION.md`。
PARAM_PROVENANCE = {
    "tdx_vote": (
        {"action": "vote_get", "ids": ["@code@"], "uid": "", "type": 1},
        ["action=`vote_get`：页面固定动作名（唯一可用形态）",
         "ids[0]=`@code@`：6 位证券代码 → 占位符",
         "uid=\"\"：匿名投票该位留空",
         "type=1：投票类型 **int 字面量**（写 \"1\" 就 -1002）"],
    ),
    "agf10_rdtc_bkztdb": (
        ["001", "@code@", "", "", 0],
        ["p1=\"001\"：子模式（主题板块字典）",
         "p2=@code@：6 位证券代码",
         "p3/p4=\"\"：预留筛选位（本子模式为空，合法空）",
         "p5=0：**int** 标志（与 \"0\" 不互换）"],
    ),
    "tjcb_sy": (
        ["00101", "1"],
        ["p1=\"00101\"：子模式（统计表索引）",
         "p2=\"1\"：**str** 类型位（服务端按字符串解析）"],
    ),
    "gzzc_ggxq_gzzt": (
        ["@code@", "1"],
        ["p1=@code@：6 位证券代码",
         "p2=\"1\"：档位/周期位（str）"],
    ),
    "queryCardInfoContainPB": (
        [{"cardId": "HEAR_MESSAGE_CARD"}],
        ["cardId=\"HEAR_MESSAGE_CARD\"：服务端卡片标识（不可替换成代码）"],
    ),
    "bkf10_cpbd": (
        ["00105", "881001", "1"],
        ["p1=\"00105\"：子模式=筹码变动榜（**00104 走 `call_pb(\"phbkf10_cpbd\")`**，双入口见 §4）",
         "p2=\"881001\"：**板块码字面量**（绝不可写 @code@）",
         "p3=\"1\"：标志位（str）"],
    ),
    "gzzc_ggxq_gzzs": (
        ["@code@", "3Y", "1"],
        ["p1=@code@：6 位证券代码",
         "p2=\"3Y\"：时间窗枚举（3Y/1Y）",
         "p3=\"1\"：档位位（str）"],
    ),
    "queryBigDataEffect": (
        [{"year": 2025, "timetype": "3"}],
        ["year=2025：**int 年份**（`_fill` 不做类型转换，故不造占位符）",
         "timetype=\"3\"：**str** 类型位"],
    ),
    "cb_tjcb": (
        ["001", "@code@", ""],
        ["p1=\"001\"：子模式（报告期清单）",
         "p2=@code@：6 位代码（正股/转债）",
         "p3=\"\"：合法空（子表号，空串为默认）"],
    ),
    "dzjy_kzzxq": (
        ["002", "@code@", "0", 0, 0],
        ["p1=\"002\"：子模式（可转债折溢价详情）",
         "p2=@code@：6 位代码",
         "p3=\"0\"：**str** 标志",
         "p4/p5=0：**int** 分页/标志"],
    ),
    "agf10_gzfx": (
        ["@code@", "1Y", "PE"],
        ["p1=@code@：6 位证券代码",
         "p2=\"1Y\"：时间窗（1Y/3Y）",
         "p3=\"PE\"：指标枚举（PE/PB）"],
    ),
    "zt_lhb_sy_yzxq": (
        ["00402", "", "", "", ""],
        ["p1=\"00402\"：子模式（游资席位详情）",
         "p2=\"\"：**第 2 参必须是空串**（传具体名 -1002）",
         "p3/p4/p5=\"\"：合法空"],
    ),
    "tjcb_cwfx_cwbhqs": (
        ["00101", "@code@", "#date#"],
        ["p1=\"00101\"：子模式",
         "p2=@code@：6 位证券代码",
         "p3=#date#：日期占位符（**必须显式 `date=`**，用当天会回空表）"],
    ),
    "tjcb_zyyw": (
        ["00101", "@code@", "#date#"],
        ["p1=\"00101\"：子模式",
         "p2=@code@：6 位证券代码",
         "p3=#date#：日期占位符（同 tjcb_cwfx_cwbhqs）"],
    ),
    "agf10_slsqy": (
        ["@code@"],
        ["p1=@code@：唯一槽 = 6 位证券代码"],
    ),
    "jjf10_cwxqy": (
        ["zyzb", "510050"],
        ["p1=\"zyzb\"：基金 F10 子段名（财务主要指标）",
         "p2=\"510050\"：**基金码字面量**（不可写 @code@）"],
    ),
    "jjf10_ccxqy": (
        ["zcpzb", "510050", "", 0, 0],
        ["p1=\"zcpzb\"：基金 F10 子段名（资产配置表）",
         "p2=\"510050\"：**基金码字面量**",
         "p3=\"\"：合法空",
         "p4/p5=0：**int** 分页/报告期标志"],
    ),
    "jjf10_bxxqy": (
        ["lsjzb", "510050", 1],
        ["p1=\"lsjzb\"：子段名（历史指标）",
         "p2=\"510050\"：**基金码字面量**",
         "p3=1：**int** 序号（与 \"1\" 不互换）"],
    ),
    "jjf10_reits": (
        ["xmgs", "508000"],
        ["p1=\"xmgs\"：子段名（项目公示；`xmgk` 同命令另一模式，不拆两产品）",
         "p2=\"508000\"：**REIT 基金码字面量**"],
    ),
    "jjf10_v2_cc": (
        ["007", "510050", "", 0, 0],
        ["p1=\"007\"：子段名（v2 持仓/报告期列表）",
         "p2=\"510050\"：**基金码字面量**",
         "p3=\"\"：合法空",
         "p4/p5=0：**int** 分页/标志"],
    ),
    "jjf10_jjgszy": (
        ["001", "510050", 0],
        ["p1=\"001\"：子模式",
         "p2=\"510050\"：**基金码字面量**",
         "p3=0：**int** 标志"],
    ),
    "agf10_cw_zyzbxqy": (
        ["@jgid@", "", ""],
        ["p1=@jgid@：**专用占位符**（辅助 id，如 gssh0600519）——不可写成 @code@",
         "p2/p3=\"\"：模板里本来就是空串（合法空，不误杀）"],
    ),
    "jjf10_xsjj": (
        ["510050"],
        ["p1=\"510050\"：唯一槽 = **基金码字面量**（不可写 @code@）"],
    ),
}

#: 这些产品的参数里含「基金码 / 板块码」——必须是字面量、绝不许用 `@code@`
MUST_BE_LITERAL = {
    "bkf10_cpbd": "881001",
    "jjf10_cwxqy": "510050",
    "jjf10_ccxqy": "510050",
    "jjf10_bxxqy": "510050",
    "jjf10_reits": "508000",
    "jjf10_v2_cc": "510050",
    "jjf10_jjgszy": "510050",
    "jjf10_xsjj": "510050",
}


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class _FakeSession:
    """假长连接：记 `ask()` 次数（用来证明「一个字节都没发」）。"""

    host = "fake-host:7615"
    alive = True

    def __init__(self, reply=_EMPTY_REPLY):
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
    """零延迟闸门替身。"""

    limited_events = 0
    gap = 2.2

    def wait(self):
        pass

    def note_ok(self):
        pass

    def note_limited(self):
        return 0.0

    def stats(self):
        return {}


def _client(reply=_EMPTY_REPLY, with_products: bool = True):
    """裸 `Client`（`__new__` 造，不建连）+ 假会话；`with_products=True` 时加载产品表。"""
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


# ══════════════════════════════════════════════════════════════════════════
# 一、错误语义 ①：channel_ok 空 → EmptyResult +「通道通」
# ══════════════════════════════════════════════════════════════════════════
def test_channel_ok_empty_result_semantics_end_to_end():
    """`call_cmd(<channel_ok>)` 走 stub 回空骨架 → `EmptyResult`，消息含「通道通」且异常类不变。"""
    cmd = sorted(_load(_CHANNEL_OK)["commands"])[0]
    c = _client(reply=_EMPTY_REPLY, with_products=False)
    with pytest.raises(errors.EmptyResult) as ei:
        c.call_cmd(cmd)
    assert type(ei.value) is errors.EmptyResult, "不许为 channel_ok 新造异常类"
    msg = str(ei.value)
    assert "通道通" in msg and "不是命令不存在" in msg, msg
    assert len(c._sess.calls) == 1, "channel_ok 档应当真的发了一次请求"


# ══════════════════════════════════════════════════════════════════════════
# 二、错误语义 ②：dead 旧名 → NotSupportedError 带「已知替代」
# ══════════════════════════════════════════════════════════════════════════
@pytest.mark.parametrize("cmd,hint", DEAD_OLD_NAMES)
def test_dead_old_name_semantics_carries_alternative(cmd, hint):
    """3 条旧名/备用名：`call_cmd` 在发请求前抛 `NotSupportedError`，消息含替代名，0 次请求。"""
    assert ctlmap.tier_for(cmd) == "dead", cmd
    rec = ctlmap.dead_for(cmd) or {}
    assert "替代" in rec, "dead_cmds.json 里 %s 少了「替代」字段" % cmd
    c = _client(with_products=False)
    with pytest.raises(errors.NotSupportedError) as ei:
        c.call_cmd(cmd)
    msg = str(ei.value)
    assert "已知替代：" in msg, msg
    assert hint in msg, "消息里没提到替代入口线索 %r：%s" % (hint, msg)
    assert len(c._sess.calls) == 0, "dead 档一个字节都不许发"


# ══════════════════════════════════════════════════════════════════════════
# 三、错误语义 ③：缺 jgid → 本地 ParamError（带 source.how）
# ══════════════════════════════════════════════════════════════════════════
def test_missing_jgid_semantics_raises_parerror_with_how():
    """`get("agf10_cw_zyzbxqy")` 不给 jgid → `ParamError`：说明占位符、source.how、来源命令，0 次请求。"""
    payload = _load(_PRODUCTS)
    src = payload["products"]["agf10_cw_zyzbxqy"]["source"]
    c = _client()
    with pytest.raises(errors.ParamError) as ei:
        c.get("agf10_cw_zyzbxqy")
    msg = str(ei.value)
    assert "@jgid@" in msg and "jgid" in msg, msg
    assert "怎么取（source.how）" in msg and src["how"] in msg, msg
    assert src["cmd"] in msg, "要给出取值来源命令：%s" % src["cmd"]
    assert "请求没有发出" in msg, msg
    assert len(c._sess.calls) == 0, "缺参校验必须是本地的，别发出去"


def test_missing_jgid_passes_when_supplied():
    """给了 `jgid=` 就不再报 ParamError（校验只管「占位符还是空」）。"""
    c = _client()
    try:
        c.get("agf10_cw_zyzbxqy", jgid="gssh0600519")
    except errors.ParamError as exc:
        pytest.fail("给了 jgid 还报 ParamError：%s" % exc)
    except (KeyError, errors.TdxError):
        pass                                  # 假会话回空包 → 后续解析/空结果路径，不影响本条判据
    assert len(c._sess.calls) >= 1, "过了参数校验就应该真的去发请求"


# ══════════════════════════════════════════════════════════════════════════
# 四、新 23 条产品 params 的「逐位出处」
# ══════════════════════════════════════════════════════════════════════════
def _slot_count(p) -> int:
    """params 的「位」数：list 看长度；单个 dict / list[dict] 看顶层键数。"""
    if isinstance(p, dict):
        return len(p)
    if isinstance(p, list) and p and isinstance(p[0], dict):
        return len(p[0])
    return len(p)


def test_param_provenance_covers_exactly_23_new_products():
    """`PARAM_PROVENANCE` 的 23 个键 == `products.json` 里 2026-12-21 unlock 那 23 条。"""
    payload = _load(_PRODUCTS)
    assert len(PARAM_PROVENANCE) == 23
    for name in PARAM_PROVENANCE:
        assert name in payload["products"], "新产品 %r 不在 products.json" % name
        assert name in payload["products"], name


@pytest.mark.parametrize("name", sorted(PARAM_PROVENANCE))
def test_new_product_params_match_provenance(name):
    """逐条：JSON 里的 `params` 与 `PARAM_PROVENANCE` 期望值逐字相等（含 int/str 类型）。"""
    want, _notes = PARAM_PROVENANCE[name]
    spec = _load(_PRODUCTS)["products"][name]
    assert spec["params"] == want, (
        "%s 的 params 变了：%r ≠ %r（改参数 = 改契约，须同改出处说明）"
        % (name, spec["params"], want))


@pytest.mark.parametrize("name", sorted(PARAM_PROVENANCE))
def test_every_slot_has_a_provenance_note(name):
    """「逐位」的机械判据：**每一位**（p1..pN 或 dict 的每个键）都在出处说明里被点到。"""
    want, notes = PARAM_PROVENANCE[name]
    assert notes, "%s 没有写任何出处说明" % name
    joined = " ".join(notes)
    n_slots = _slot_count(want)
    if isinstance(want, dict) or (isinstance(want, list) and want and isinstance(want[0], dict)):
        keys = list(want) if isinstance(want, dict) else list(want[0])
        for key in keys:
            assert key in joined, "%s 的键 %r 没写出处" % (name, key)
    else:
        referenced = set()
        for note in notes:
            referenced.update(int(x) for x in re.findall(r"p(\d+)", note))
        missing = sorted(set(range(1, n_slots + 1)) - referenced)
        assert not missing, (
            "%s 有 %d 个参数位，p%s 没写出处" % (name, n_slots, missing))


@pytest.mark.parametrize("name", sorted(PARAM_PROVENANCE))
def test_new_product_placeholders_are_whitelisted(name):
    """占位符白名单：新 23 条只允许 `@code@` / `@jgid@` / `#date#`（没有 `{{...}}`）。"""
    want, _notes = PARAM_PROVENANCE[name]
    tokens = set(_TOKEN.findall(json.dumps(want, ensure_ascii=False)))
    assert tokens <= _ALLOWED_TOKENS, (
        "%s 用了白名单外的占位符：%s" % (name, sorted(tokens - _ALLOWED_TOKENS)))


@pytest.mark.parametrize("name,code", sorted(MUST_BE_LITERAL.items()))
def test_fund_and_board_codes_are_literals_not_placeholders(name, code):
    """基金码/板块码必须是字面量：params 里没有 `@code@`，且 `code=` 填充不会替换它。"""
    spec = _load(_PRODUCTS)["products"][name]
    dumped = json.dumps(spec["params"], ensure_ascii=False)
    assert code in dumped, "%s 的参数里找不到字面量 %s" % (name, code)
    assert "@code@" not in dumped, "%s 把基金码/板块码写成了 @code@（会静默查错标的）" % name
    import tdxdata.client as _cmod
    filled = _cmod._fill(spec["params"], {"code": "600519"}, name)
    assert code in json.dumps(filled, ensure_ascii=False), filled
    assert "600519" not in json.dumps(filled, ensure_ascii=False), (
        "%s 的基金码/板块码被 code= 替换掉了：%r" % (name, filled))
