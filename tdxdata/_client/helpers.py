# -*- coding: utf-8 -*-
"""跨模块共享的**纯模块级**函数与常量（v0.4 T16 起从 `tdxdata/client.py` 搬出）。

为什么要一个独立模块
--------------------
`client.py` 是门面（Client 类 + 生命周期），实现体在 `_client/` 的 mixin 模块里。
mixin 模块的**方法体**要调用这些纯函数（占位符替换 / 行解析 / 数值换算 / 常量表），
但它们既不属于某个 mixin、也不该被多个 mixin 互相 import（T22 判据：mixin 之间
不得互相 import）。所以统一落在这里，由 `_client/*` 各自 `from .helpers import ...`；
`tdxdata.client` 再把同名全部再导出（旧 `<module>._hhmm` 之类的调用点不变）。

注意：`_catalog` / `_templates` / `_warn_if_date_stale` **不在本模块定义** ——
它们读写的模块级可变状态会被测试 monkeypatch（`tdxdata.client._CATALOG` /
`_DATA` / `_DATE_WARNED`），所以定义与读取必须待在 `tdxdata.client` 同一命名空间；
本模块只留占位名，由 `client.py` 导入时覆盖（见 `_fill` 的告警钩子）。
"""
from __future__ import annotations

import dataclasses
import json
import os
import threading
import time
import warnings
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from typing import Any

from .. import _core, errors, series_kinds, symbols, timeliness
from .. import _logging as _logging_mod
from .._engine import ctlmap
from .._engine import pacer as _pacer_mod
from ..calendar import TradeCalendar
from ..master import SecMaster
from ..sections.macro import Macro as _Macro
from ..enums import Adjust, KlinePeriod, Status
from ..models import (
    Bar, Bars, Dataset, MinutePoint, Minutes, ProductInfo, Provenance,
    Quote, Quotes, Table, Tick, Ticks, ClockSource,
)
from ..timeliness import FINAL_CUTOFF_HHMM, NowInfo

#: 三个由 `tdxdata.client` 在导入时覆盖的钩子（占位只为名字可解析；见模块 docstring）。
_catalog = None          # type: ignore[assignment]
_templates = None        # type: ignore[assignment]


def _warn_if_date_stale() -> None:
    """占位：`tdxdata.client` 导入后替换为它自己的实现（读 client 模块的 `_DATE_WARNED`）。"""
    return None


# KlinePeriod 枚举 → 协议周期字符串（**不能用 name.lower()**：MIN_60 会变成 min_60）
_PERIOD_STR = {
    "MIN_1": "1m", "MIN_5": "5m", "MIN_15": "15m", "MIN_30": "30m",
    "MIN_60": "60m", "DAY": "day", "WEEK": "week", "MONTH": "month",
    "SEASON": "season",
}

# 服务端实测无数据：明确报错，不返回空列表
_PERIOD_DEAD = {"MIN_3": "3m", "YEAR": "year", "YEAR_ALT": "year"}

# 记录哪些方法尚未实现（诚实告知，而不是静默返回空）
# 2026-10-25：`get_universe` 已实现（PBMultiHQ 参数解构后可按市场翻页），从本表移除。
# 2026-10-27：`get_quotes` 已实现（改走 `PBCombHQ`，它的 field4 就是代码列表），从本表移除。
_NOT_IMPL = {
}

# `Adjust` → PBFXT `field8`（**枚举值不是协议码**：Adjust.QFQ==1，而协议 1 表示不复权）
_ADJUST_CODE = {"NONE": 1, "QFQ": 3, "HFQ": 2}

_ADJUST_NAME = {1: "NONE", 2: "HFQ", 3: "QFQ", 4: "FIELD8_4"}

#: `Client.capabilities()` 的**列名 → `Capability` 字段名**（阶段 6）。
#:
#: 唯一不一致的是 `capability` ← `name`：对外叫 `capability` 是为了自解释
#: （"这一行说的是哪种能力"），而内部字段叫 `name` 是为了跟 `ProductInfo` 等
#: 既有 dataclass 的口径一致。**不改列名**：列名是对外契约（测试逐列核对）。
_CAP_FIELD = {
    "instrument": "instrument",
    "capability": "name",
    "interface": "interface",
    "available": "available",
    "reason": "reason",
    "evidence": "evidence",
    "workaround": "workaround",
}

#: 默认节流间隔的**唯一**来源是 `_engine/pacer.BASE_GAP`。
#: 别在这里再写一个 2.2：两个常量各写一遍的结果是"改了 pacer 没改 Client"，
#: 而 `Client(gap=…)` 又会把它当初始值传给进程级闸门 —— 两处不一致时行为取决于谁先被读。
_DEFAULT_GAP = _pacer_mod.BASE_GAP

# ── 工具 ──────────────────────────────────────────────────────────────────
# 日内周期（有 time）；日线及以上 Second=0，不该显示成 00:00
_INTRADAY = {"1m", "5m", "15m", "30m", "60m"}

# `get_indicators` 的默认指标规格：(指标名, 默认参数)
_IND_DEFAULTS = (
    ("ma", {"n": (5, 10, 20)}),
    ("ema", {"n": (12, 26)}),
    ("macd", {}),
    ("kdj", {}),
    ("rsi", {"n": (14,)}),
    ("boll", {}),
)

_IND_DEFAULT_PARAMS = {k: v for k, v in _IND_DEFAULTS}
# 阶段 C 新增的确定性数学指标：可点名使用（indicators=["hv"]），但**不进默认全集**，
# 默认输出与修复前逐列一致（只许扩展的底线）。
_IND_DEFAULT_PARAMS.update({
    "hv": {"n": (20,)},
    "momentum": {"n": (20,)},
    "sharpe": {"n": (20,)},
    "max_drawdown": {"n": (20,)},
})
_IND_NAMES = tuple(_IND_DEFAULT_PARAMS)

#: "服务端把连接掐了"的错误码：Winsock(10053/10054) + POSIX(104/103/54/32)。
#: 两边都要认 —— 同一份代码在不同包装层下，有时只填 `winerror`、有时只填 `errno`。
_RESET_CODES = frozenset({10053, 10054, 104, 103, 54, 32})

def _peer_reset(exc: BaseException) -> bool:
    """这个传输异常是不是"**服务端主动踢人**"（限流的实证信号）。

    只有连接被**重置/中止**才算限流信号：
    `WinError 10053/10054`、`ECONNRESET`、`ECONNABORTED`、`EPIPE`
    （诊断实测被限流时就是 10053）。

    `ConnectionRefusedError`（端口没开 / 防火墙 / 完全离线）和超时**都不是** ——
    把它们当限流会把进程级间隔从 2.2s 顶到 12.0s 上限，而回落需要
    48 次成功调用（≈9.6 分钟），且**同进程其它 Client 一起变慢**。
    """
    if isinstance(exc, errors.RateLimited):
        return True
    if isinstance(exc, (ConnectionRefusedError, TimeoutError)):
        return False
    for attr in ("winerror", "errno"):
        if getattr(exc, attr, None) in _RESET_CODES:
            return True
    return False

def _indicator_columns(ind, bars, spec):
    """把 `indicators` 规格展开成 `[(列名, 与 bars 等长的序列)]`。

    规格形态（API设计.md §2.7）：
      · `None`            → 全套默认
      · `["ma", "rsi"]`   → 按名字，用默认参数
      · `{"ma": {"n": [5, 20]}, "macd": {"fast": 8}}` → 自定义参数
    """
    if spec is None:
        items = [(k, dict(v)) for k, v in _IND_DEFAULTS]
    elif isinstance(spec, dict):
        items = [(str(k), dict(v or {})) for k, v in spec.items()]
    else:
        items = [(str(k), {}) for k in spec]

    out = []
    for raw_name, params in items:
        name = raw_name.strip().lower()
        if name not in _IND_DEFAULT_PARAMS:
            raise ValueError("不认识的指标 %r；可用：%s"
                             % (raw_name, " / ".join(_IND_NAMES)))
        dflt = _IND_DEFAULT_PARAMS[name]

        if name in ("ma", "ema"):
            ns = params.get("n", dflt["n"])
            if isinstance(ns, int):
                ns = (ns,)
            for n in ns:
                out.append(("%s%d" % (name, int(n)),
                            getattr(ind, name)(bars, int(n))))
        elif name == "rsi":
            ns = params.get("n", dflt["n"])
            if isinstance(ns, int):
                ns = (ns,)
            for n in ns:
                out.append(("rsi%d" % int(n), ind.rsi(bars, int(n))))
        elif name == "macd":
            dif, dea, hist = ind.macd(bars,
                                      fast=int(params.get("fast", 12)),
                                      slow=int(params.get("slow", 26)),
                                      signal=int(params.get("signal", 9)))
            out += [("dif", dif), ("dea", dea), ("macd", hist)]
        elif name == "kdj":
            k, d, j = ind.kdj(bars, n=int(params.get("n", 9)),
                              k=int(params.get("k", 3)), d=int(params.get("d", 3)))
            out += [("k", k), ("d", d), ("j", j)]
        elif name == "boll":
            up, mid, low = ind.boll(bars, n=int(params.get("n", 20)),
                                    k=int(params.get("k", 2)))
            out += [("boll_upper", up), ("boll_mid", mid), ("boll_lower", low)]
        elif name in ("hv", "momentum", "sharpe", "max_drawdown"):
            ns = params.get("n", dflt["n"])
            if isinstance(ns, int):
                ns = (ns,)
            for n in ns:
                out.append(("%s%d" % (name, int(n)),
                            getattr(ind, name)(bars, int(n))))
    return out

def _hhmm(seconds) -> str:
    """`Second` 字段（自 00:00 起的秒数）→ `HH:MM`；无效/零值返回空串。"""
    try:
        s = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if not 0 < s < 86400:          # 0 视为「无时间」（日线就是 0）
        return ""
    return "%02d:%02d" % (s // 3600, s % 3600 // 60)

def _bar_as_of(bar) -> str | None:
    """一根 `Bar` 的「数据时刻」字符串（容器 `provenance.as_of` 用它）。

    日线及以上 → `"YYYY-MM-DD"`；分钟线 → `"YYYY-MM-DD HH:MM"`（服务端本来就给
    周期**结束**时刻）。`date` 解析不出来 → `None`（**不拿今天顶替**）。
    """
    d = timeliness.parse_yyyymmdd(getattr(bar, "date", ""))
    if d is None:
        return None
    t = str(getattr(bar, "time", "") or "").strip()
    return "%s %s" % (d.isoformat(), t) if t else d.isoformat()

def _parse_stamp(stamp) -> datetime | None:
    """`Quote.server_time`（`"2026-10-27 15:30:02"`）→ `datetime`；解析不了 `None`。"""
    text = str(stamp or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None

def _breadth_unknown_msg(code) -> str:
    """`get_breadth()` 收到**未登记**代码时的报错文案。

    要求（Lead 2026-10-27）：必须**列出已登记的 4 个代码**并指路原始通道。
    为什么不猜：同一批 `880xxx` 里既有价格序列也有家数/点位序列，返回形状完全一样，
    按位置猜含义 = 把一个量当另一个量用 —— 报错比这好。
    """
    known = "、".join("%s（%s）" % (s.code, s.name)
                      for s in (series_kinds.NON_PRICE_SERIES[c]
                                for c in sorted(series_kinds.NON_PRICE_SERIES)))
    return (
        "get_breadth 只接受**已实证**的广度/指标序列代码：%s。\n"
        "%r 没有登记 —— 本库**不猜**未登记代码的字段含义（同一条 PBFXT 返回的"
        "open/high/low/close 在不同代码上可能是价格、家数或指标点位，猜错就是把"
        "一个量当另一个量用）。\n"
        "要原始数据请走**未加工**的通道：`c.call(cmd, ctl, params)`（数据中心命令），"
        "或 `tdxdata._engine.hq_pb.get_bars(...)`（PB 行情命令）；"
        "若它确实是价格序列，直接用 `get_bars()`。" % (known, code))

def _f(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default

def _quote_from_page_row(raw: dict, market: int = 6) -> Quote:
    """`PBMultiHQ`（`get_market_page` 一页）的一行 → `Quote`。**纯函数**，不联网。

    ⚠️ `VOL`/`AMOUNT` **会被传进 `Quote`**（2026-10-27 修复的 bug）：
    这两列只要在响应里就有真值，但旧代码构造 `Quote` 时**没传**这两个字段 ——
    于是真值躺在 `raw` 里、对外却报 `0.0`。属于"数据在手里却报假值"，比"没要这一列"更隐蔽。

    行里**没有**该列 → `None`（不是 `0.0`）。⚠️ 默认 `cols` 只有 `NOW/CLOSE/NAME` 三列，
    所以默认调用两个字段都是 `None`；要量额得显式把 `"AMOUNT"`/`"VOL"` 加进
    `get_market_page(cols=...)`（不改默认，免得动既有请求）。

    ⚠️ `open/high/low` 同理（DEF-010，2026-10-28）：`PBMultiHQ` 回的 `OPEN`/`MAX`/`MIN`
    三列也一直躺在 `raw` 里、构造 `Quote` 时没传 —— 与当年 `VOL`/`AMOUNT` 是同一个病
    （"数据在手里却报 0.0"）。修法与 `vol`/`amount` 同口径：列在就照实转、列不在就是
    `None`。⚠️ 只动本函数：:1077 附近的 `open=_f(r.get("Open"))` 是 `PBCombHQ`
    （`get_quotes`）通道，不在本缺陷范围。
    """
    raw = dict(raw)
    return Quote(
        market=int(_f(raw.get("Setcode"), market)),
        code=str(raw.get("Code", "")).strip(),
        price=_f(raw.get("NOW")),
        pre_close=_f(raw.get("CLOSE")),
        # 列在就照实转（含真值 0）；列不在 → None
        open=_num_or_none(raw, "OPEN"),        # DEF-010：OPEN/MAX/MIN 真值进字段
        high=_num_or_none(raw, "MAX"),
        low=_num_or_none(raw, "MIN"),
        vol=_num_or_none(raw, "VOL"),
        amount=_num_or_none(raw, "AMOUNT"),
        name=str(raw.get("Name", "")).strip(),
        raw=raw,
    )

def _collect_ticks(fetch, market: int, code: str, want: int, max_pages: int = 50):
    """**翻页取逐笔的纯逻辑**（`fetch(anchor) -> parse_ticks() 的字典或 None`）。

    抽成纯函数是为了**离线可测**：翻页/去重/排序这几条最容易出错，不该只能靠实网验。

    * 首页锚点 `"0"`；之后 `anchor = 上一页 anchor[0]`（**区间起点**，不是行里的 `Second`）
    * 去重键 = **行序号**（`区间起点 + 行内下标`）—— 多页衔接既不重复也不丢
    * 停止：拿到 `want` 条 / 某页 0 行 / 区间起点为 0 或 `起点==终点` / 翻满 `max_pages`
    * 返回**时间升序**（序号升序）的最近 `want` 条
    """
    seen: set[int] = set()
    picked: list[tuple[int, Tick]] = []
    anchor = "0"
    for _page in range(max(1, int(max_pages))):
        got = fetch(anchor)
        if not got or not got.get("rows"):
            break
        start = (got.get("anchor") or (None, None))[0]
        for i, row in enumerate(got["rows"]):
            seq = (start + i) if isinstance(start, int) else i
            if seq in seen:
                continue
            seen.add(seq)
            picked.append((seq, _tick_from_row(row, market, code)))
        if len(picked) >= want:
            break
        nxt = got.get("anchor")
        if not nxt or nxt[0] == 0 or nxt[0] == nxt[1]:
            break
        anchor = str(nxt[0])
    picked.sort(key=lambda pair: pair[0])
    return [pair[1] for pair in picked[-want:]]

def _tick_from_row(raw: dict, market: int, code: str) -> Tick:
    """把 `PBTickEx` 的一行（**全是字符串**）转成 `Tick`。

    `Second` 是**当日秒数**（`40978` → `11:22:58`），不是 `HHMMSS`、也不是序号。
    `Now`/`NowVol` 是字符串小数/整数，容错转 `float`，转不动就记 `None`
    （**不填 0.0**：0.0 会被当成真实成交价/量）。
    """
    sec = _num_or_none(raw, "Second")
    if sec is None:
        hhmmss = None
    else:
        s = int(sec)
        hhmmss = "%02d:%02d:%02d" % (s // 3600, (s // 60) % 60, s % 60)
    return Tick(
        market=market,
        code=code,
        time=hhmmss,
        price=_num_or_none(raw, "Now"),
        vol=_num_or_none(raw, "NowVol"),
        raw=dict(raw),
    )

def _quote_from_row(raw: dict) -> Quote:
    """`PBCombHQ` 的一行列值（`{列名: 原值}`）→ `Quote`（**纯函数**，不联网，便于离线用例）。

    `vol`/`amount` 用 `_num_or_none()`：列在就照实转（盘前的 `0` 是服务端真值），
    列不在 → `None`（**绝不**用 0 冒充"没有这一列"）。
    """
    return Quote(
        market=_i(raw.get("Setcode")),
        code=raw.get("Code", ""),
        price=_f(raw.get("NOW")),
        pre_close=_f(raw.get("CLOSE")),
        open=_f(raw.get("OPEN")),
        high=_f(raw.get("MAX")),
        low=_f(raw.get("MIN")),
        vol=_num_or_none(raw, "VOL"),
        amount=_num_or_none(raw, "AMOUNT"),
        name=raw.get("Name", ""),
        server_time=_stamp(raw.get("HqDate", ""), raw.get("HqTime", "")),
        raw=raw,
    )

def _num_or_none(raw: dict, key: str) -> float | None:
    """列**存在**就转 float（服务端真值 0 也照填）；**列不存在**返回 None。

    为什么要和 `_f()` 分开：`PBCombHQ` 的列是我们按名字要的，少要一列时
    `raw.get("VOL")` 是 None，`_f()` 会把它变成 0.0 —— 于是"没这列"和"这列真是 0（盘前）"
    混成同一个 0，下游分不开就是假数据。所以这里必须先判 `key in raw`。
    """
    if key not in raw:
        return None
    try:
        return float(raw[key])
    except (TypeError, ValueError):
        return None

def _vol_kind(code: str) -> str:
    """按**代码段白名单**判品种类别，只用于 `vol` 单位换算（不做任何启发式猜）。

    为什么需要它：服务端 `vol` 的**原始单位随品种和周期变**，实测表见
    `_vol_to_hand()` 的注释。判定**只按前缀**，因为"`amount/vol` 像不像收盘价"
    这类启发式会被行情抖动误判（尤其指数/板块的点位与成交额没有价格关系）。

    实测样本（2026-10-27，日线，`amount/vol` 恒等式）：
      · `stock`：600519 比 0.998 / 000001 0.995 / 300750 1.002 / 688981 1.002 /
        920091 1.004 / 510300 1.000 / 159915 1.001 → 全部 ≈1 ⇒ 原始单位是**股/份**
      · `bond`（可转债 110/111/113/118/123/127…）：113054 比 **9.99**、110077 比 9.95
        ⇒ `amount/vol = 收盘价 × 10` ⇒ 原始单位是**手**（1 手 = 10 张 = 1000 元面值）
      · `repo`（逆回购 204/131）：204001、131810 比 888.9，但 `amount/vol` **恰好 1000.000**
        ⇒ 原始单位是**手**（1 手 = 1000 元面值）；回购的 `close` 是**利率**，不是价格
      · `index`（999/399/899 指数 + 880/881 板块）：999999 比 0.454、399001 0.133、
        899050 2.024、880903 0.904 —— 指数点位与成交额没有价格关系，恒等式**不适用**；
        这里靠 2026-10-26 与东财的逐值交叉核对定案（上证 552,842,880 vs 东财 552,842,912 **手**）
        ⇒ 原始单位是**手**
      · 其它一律按 `stock`（ETF 实测与股票同口径，不需要单独分支）
    """
    c3 = code[:3]
    if c3 in ("880", "881"):                    # 通达信板块指数（与指数同口径）
        return "index"
    if c3 in ("999", "399", "899"):             # 上证/深证/北证指数
        return "index"
    if c3 in ("110", "111", "113", "118", "123", "127", "128"):
        return "bond"                           # 沪/深可转债
    if c3 in ("204", "131"):
        return "repo"                           # 沪/深逆回购
    return "stock"

def _vol_to_hand(vol, code: str, per: str):
    """把 `Bar.vol` 归一化成**手**（对外唯一单位，2026-10-27 起）。

    实测表（2026-10-27；"周线=日线/100" 用**周线 vol 与日线求和对比**验证：
    vol 比值恒为 **0.010**、`amount` 比值恒为 **1.000**，五个品类全部如此）：

    ================  ==========  ============  ==================
    品类              日线        周线/月线     分钟线（60m/5m/…）
    ================  ==========  ============  ==================
    `stock`（含 ETF） **股**      手(=日线/100) **股**
    `bond` 可转债     **手**      日线/100      **手**
    `repo` 逆回购     **手**      未实测        ？→ 按日线同类处理
    `index` 指数/板块 **手**      日线/100      **`amount/100` 派生值 → 不可用，给 None**
    ================  ==========  ============  ==================

    于是换算系数（保证出口恒为手）：

    | 品类 | 日线 | 分钟线 | 周线 / 月线 |
    |---|---|---|---|
    | `stock` | **÷100** | **÷100** | 不变（已经是手） |
    | `bond`/`repo` | 不变（已经是手） | 不变（已经是手） | **×100**（服务端给的是"日线/100"） |
    | `index` | 不变（已经是手，日线是真值） | **`None`**（派生值，不提供） | **×100** |

    ⚠️ `index` 的**分钟线**原始值是 `amount/100` —— **派生值，不是成交量**，
    所以给 **`None`**（原始值仍留在 `raw["Volume"]`）。依据是本库红线：
    **拿不到就给 `None`，不许拿派生值冒充** —— 999999 的 60m `vol` 折算成手是
    **2.86 万亿股/小时**，当股讲 28.6 亿股也和大盘量级不符，怎么解释都不成立。
    实测证据：999999 / 880903 / 899050 的分钟线 `amount/vol` **恰好 100.000**
    （整数、一点不差，不可能是真实均价），而它们的 `amount` 与当日日线合计的
    比值是 1.0000 / 1.0002 ⇒ **amount 是真的，`vol` 是拿 amount 造出来的**。

    ⚠️ 换算**不允许四舍五入**（茅台 1,058,872 股 → 10,588.72 手），
    原始值完整保留在 `Bar.raw["Volume"]`。
    """
    if vol is None:
        return None
    try:
        x = float(vol)
    except (TypeError, ValueError):
        return vol
    kind = _vol_kind(code)
    if kind == "index" and per in _INTRADAY:
        return None                              # 派生值，不提供（原值见 raw）
    hand_native = kind != "stock"                # 日线本来就是"手"的品类
    higher = per in ("week", "month")            # 服务端在这两档给的是"日线值/100"
    if hand_native:
        return x * 100.0 if higher else x
    return x if higher else x / 100.0

def _i(v, default: int = 0) -> int:
    """宽松转 int（服务端偶尔给空串/None，别让一行坏数据炸掉整批）。"""
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default

def _stamp(date: str, time_: str) -> str:
    """`HqDate`/`HqTime`（`20261026` / `153002`）→ `2026-10-26 15:30:02`。

    原样值另存在 `Quote.raw` 里，这里只是给人看时好读一点；
    格式对不上就原样拼回去，绝不猜。

    ⚠️ `HqTime` **经常不足 6 位**：服务端把它当整数存，**前导 0 会被吃掉** ——
    上午 09:42:58 给的是 `"94258"`（5 位）、00:05:09 会给 `"509"`（3 位）。
    2026-10-27 修：**纯数字且长度 ≤ 6 → 左补 0 到 6 位**再格式化
    （`"94258"` → `"094258"` → `09:42:58`）；
    长度 > 6 或含非数字 → **原样返回**（守住"绝不猜"）。
    """
    d, t = str(date or ""), str(time_ or "")
    if len(d) == 8 and d.isdigit():
        d = "%s-%s-%s" % (d[:4], d[4:6], d[6:])
    if t.isascii() and t.isdigit() and 0 < len(t) <= 6:
        p = t.zfill(6)
        t = "%s:%s:%s" % (p[:2], p[2:4], p[4:])
    return ("%s %s" % (d, t)).strip()

def _adjust_code(adjust) -> tuple[int, str]:
    """`Adjust` / 字符串 → `(PBFXT field8, 口径名)`。

    **裸 `int` 一律拒绝**：`Adjust.QFQ == 1`，而协议里 `1` 表示"不复权" ——
    真把 `int(Adjust.QFQ)` 塞进请求，用户会拿到原始价却以为拿到了前复权价。
    这种错会静默算错收益率，所以宁可变麻烦也要拦。
    """
    if isinstance(adjust, Adjust):                 # 必须先判枚举（IntEnum 也是 int）
        name = adjust.name
    elif isinstance(adjust, str):
        name = adjust.strip().upper() or "NONE"
    elif adjust is None:
        name = "NONE"
    else:
        raise ValueError(
            "adjust 只接受 Adjust 枚举或字符串 %s；收到 %r。"
            "⚠️ 不要传裸 int —— 枚举值与协议码不同（Adjust.QFQ==1 而协议 1=不复权）"
            % ("/".join(_ADJUST_CODE), adjust))
    if name not in _ADJUST_CODE:
        raise ValueError("adjust 不认识：%r（可用 %s）"
                         % (adjust, " / ".join(_ADJUST_CODE)))
    return _ADJUST_CODE[name], name

_PLACEHOLDERS = {
    "code": "600519",          # 股票代码占位符的默认值（茅台，各命令都用得起）
    "date": "2026-10-23",      # 上次校准的交易日；**过期会告警**（见 _warn_if_date_stale）
}

def set_default_date(date: str) -> None:
    """改掉 `#date#` 占位符的默认日期（进程级）。

    默认值是**写死的常量**（上次校准日），不随日历走 —— 用它取数会一直是同一天。
    长期跑批请显式传 `date=`；确需换默认值时用本函数，例如：

    ```python
    tdxdata.set_default_date("2026-10-23")
    ```
    """
    from datetime import date as _date

    text = str(date).strip().replace("/", "-")
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            from datetime import datetime as _dt
            _dt.strptime(text, fmt)
            break
        except ValueError:
            continue
    else:
        raise errors.ParamError(
            "set_default_date 只接受 YYYY-MM-DD 或 YYYYMMDD，收到 %r" % (date,))
    _PLACEHOLDERS["date"] = text

def _fill(params: Any, kwargs: dict, name: str) -> Any:
    """把产品参数里的占位符替换成 kwargs 的值（返回新对象，不改原模板）。

    支持的占位符：
        `@code@` / `#code#` / `@code#`            → kwargs["code"]（默认 600519）
        `ctlmap.DATE_PLACEHOLDER`（含 `#date#` /
        `@date@` / `#Date#` / `#dateTime#` 等）    → kwargs[去掉前后缀] 或 kwargs["date"]
        `ctlmap.PLACEHOLDER` 其余键（如 `#SelfStock#`）
                                                 → kwargs[键名] / extra[原文] / 缺省值
        `{{searchText}}`                          → 仅在显式传 `searchText=` 或 `extra`
                                                   时替换，未传则原样保留（App JS 模板）
    """
    extra = kwargs.get("extra") if isinstance(kwargs.get("extra"), dict) else {}
    has_explicit_date = (
        "date" in kwargs
        or any(tok.strip("#@") in kwargs for tok in ctlmap.DATE_PLACEHOLDER)
        or any(tok in extra for tok in (*ctlmap.DATE_PLACEHOLDER, "@date#"))
    )
    if not has_explicit_date:
        _warn_if_date_stale()

    kw = dict(_PLACEHOLDERS)
    kw.update(kwargs)

    sub: dict[str, str] = dict(ctlmap.PLACEHOLDER)
    code_val = str(kw.get("code", _PLACEHOLDERS["code"]))
    for tok in ("@code@", "#code#", "@code#"):
        sub[tok] = code_val

    date_val = str(kw.get("date", _PLACEHOLDERS["date"]))
    for tok in (*ctlmap.DATE_PLACEHOLDER, "@date#"):
        bare = tok.strip("#@")
        sub[tok] = str(kwargs[bare]) if bare in kwargs else date_val

    # 允许用不带 #/@ 的 kwargs（如 SelfStock="600519"）覆盖对应占位符（含大小写不敏感匹配）
    bare_index: dict[str, list[str]] = {}
    for tok in sub:
        bare_index.setdefault(tok.strip("#@").lower(), []).append(tok)
    for k, v in kwargs.items():
        if k in ("code", "date", "extra"):
            continue
        val_str = "" if v is None else str(v)
        for tok in bare_index.get(str(k).lower(), ()):
            sub[tok] = val_str
        for fmt in ("#%s#", "@%s@", "@%s#"):
            cand = fmt % k
            if cand in sub:
                sub[cand] = val_str

    if "searchText" in kwargs:
        sub["{{searchText}}"] = "" if kwargs["searchText"] is None else str(kwargs["searchText"])

    for k, v in extra.items():
        sub[str(k)] = "" if v is None else str(v)

    pairs = sorted(sub.items(), key=lambda kv: len(kv[0]), reverse=True)

    def _sub_val(x: Any) -> Any:
        if isinstance(x, str):
            s = x
            for tok, val in pairs:
                if tok in s:
                    s = s.replace(tok, val)
            return s
        if isinstance(x, list):
            return [_sub_val(i) for i in x]
        if isinstance(x, dict):
            return {k: _sub_val(v) for k, v in x.items()}
        return x

    return _sub_val(params)
