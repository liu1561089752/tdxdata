# -*- coding: utf-8 -*-
"""报价 / 板块成分 / 分时 / 期权链 / 全市场列表 —— `_QuotesMixin`（v0.4 T20）。

含 `get_quotes`（PBCombHQ 多标的报价）与 `get_universe` / `iter_universe`（分页）。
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
from . import helpers as _h
from .helpers import (
    _parse_stamp, _quote_from_page_row, _quote_from_row
)


class _QuotesMixin:
    """mixin: _QuotesMixin"""

    def get_quotes(self, symbols_: Iterable[str | tuple] | str | tuple,
                   batch: int = 100, on_missing: str = "raise",
                   **kwargs) -> list[Quote]:
        """**按代码批量报价**（`PBCombHQ`），返回 `list[Quote]`（按你给的顺序）。

        这是 2026-10-27 才打通的能力 —— 之前这里抛 `NotSupportedError`：
        `PBMultiHQ` 的参数里**没有代码位**（`field2` 是列名），确实取不到指定代码的报价；
        补上这一点的是另一条命令 `PBCombHQ`，它的 `field4` 就是**代码列表**。

        覆盖：沪市 / 深市 / 创业板 / 科创板 / **北交所** / 指数 / `880xxx` 板块。
        ```python
        qs = c.get_quotes(["600519", "000001", "880903", "999999"])
        qs[0].name, qs[0].price, qs[0].pre_close     # ('贵州茅台', 1349.98, 1335.00)
        ```

        要点（都是实测）：
        * **`pre_close` 取 `CLOSE` 列** —— 本通道的 `CLOSE` 是**昨收**，不是当日收盘
          （`880903 CLOSE=551.40` 与 `get_boards` 的 CLOSE 一字不差）。
        * **没有五档**：返回列里没有 bid/ask，所以 `bid`/`ask` 恒为空
          （这是协议限制，不是没实现）。
        * **`vol` / `amount` 现在能拿到了**（2026-10-27 起）：`field2` 是我们传的列名，
          本方法多要了 `VOL` / `AMOUNT` / `LB` 三列（见 `hq_extra.COMBHQ_COLS_FULL`），
          服务端认并回列。⚠️ 列名是 **`VOL`**（不是 `VOLUME`，后者服务端不认）。
          盘前 `0` 是服务端真值；**若响应里没有该列则是 `None`**（不再拿 0 冒充）。
        * **量纲（2026-10-27 09:25 实网对拍同一交易日）**：
          `vol` 单位是 **「手」**（`210` 手 = 当日 K 线 `21000` 股，比值 0.01），
          `amount` 单位是 **「元」**（与 `Bar.amount` 比值 1.0）。
          ✅ **2026-10-27 起 `Bar.vol` 也归一化成「手」**，所以 `Quote.vol` 与
          `Bar.vol` 现在**同单位、可直接比较**（原值见 `raw`）。
          对拍明细见 `docs/VERIFICATION.md`。
        * 无效/不支持的代码服务端**静默不返回**（如老新三板 `430047`）；
          本方法会自动**对缺的码单独补一次**，仍无就抛 `EmptyResult` 并点名，
          绝不返回"少了几个"的表冒充完整结果。
        * `batch`：每次请求放几个代码。**默认 100**，上限 **447**（`hq_extra.MAX_BATCH`）。
          依据是 31 份抓包里 945 个 `PBCombHQ` 请求的实测：最大一次带 447 个码、
          回包同样 447 行且完整；≥20 码的 188 个请求里 180 个回包行数 ≥ 请求数。
          全市场 5400 只：`batch=20` 要 270 次往返（@2.2 s ≈ 10 分钟），447 只要 13 次（≈29 秒）。
          超过 447 抛 `ParamError` —— 没有证据的事不赌。
        * 每只的原始列一个不丢（多要三列后是 25 列左右），全在 `Quote.raw` 里（按服务端列名）。

        语义层（阶段 1）
        ----------------
        返回 `Quotes`（`list` 子类），`meta` 带 `as_of`（**首只的 `server_time`**，
        这是全库唯一**回包自带服务端时刻**的通道）、`status`、`fetched_at`、
        `source`、`elapsed`。盘中（< 15:35）一律 `provisional`。

        `on_missing`（阶段 3 新增）
        --------------------------
        服务端对无效代码**静默不返回**，所以"少了几只"是常态而非异常。三种策略：

        | 取值 | 行为 |
        |---|---|
        | `"raise"`（**默认，行为与旧版一字不差**） | 缺码 → `EmptyResult` 点名 |
        | `"skip"` | 丢缺失、**不抛**；`provenance.extra["missing"]` 精确列出，`requested`/`returned` 给基数 |
        | `"report"` | 同 `skip`，但额外 `warnings.warn` 一次（"我允许缺，但我要看见"） |

        ```python
        qs = c.get_quotes(["600519", "881999"], on_missing="skip")
        len(qs)                    # 1
        qs.provenance.extra["missing"]         # [{'symbol': 'sh881999', 'market': 1, 'code': '881999',
                                   #   'reason': '服务端未返回'}]   ← 键集固定，就这四个
        ```
        ⚠️ `"skip"` **不等于"静默"**：缺失清单一定在 `meta` 里，绝不是悄悄少几行。
        非法取值 → `ParamError`（在**发请求之前**炸，不白等一轮网络）。
        """
        from .._core import check_on_missing, resolve_missing
        from .._engine import hq_extra as _x

        mode = check_on_missing(on_missing)      # 非法值先炸，别白跑一轮网络
        for one in symbols.iter_symbols(symbols_):
            self._check_quote_symbol(one)        # 位数/两义走老路；港股/期货/期权走 parse_quote
        pairs = _x._pairs(symbols_)
        verdict_box: list = []                  # transport 闭包回填 (status, got)

        def transport():
            if mode == "raise":
                # 默认路径的调用形态与旧版**一字不差**（老的单测/桩只认 batch，
                # 多塞一个 kwarg 会把它们全打红 —— 而它们的桩是对的，不该改）
                cols, rows = _x.get_quotes(symbols_, batch=batch)
            else:
                cols, rows = _x.get_quotes(symbols_, batch=batch, on_missing=mode)
            out = Quotes()
            got: set[str] = set()
            for r in rows:
                out.append(_quote_from_row(dict(zip(cols, r))))
                got.add(r[0])
            info = self._now()
            stamp = getattr(out[0], "server_time", "") if out else ""
            data_at = _parse_stamp(stamp)
            status = timeliness.judge_quote(info, data_at)
            verdict_box.append((status, got))
            return out, stamp or None

        out = self._fetch(self._FetchSpec(
            cmd="HQServ:PBCombHQ", ctl=0x11, shape="series",
            transport=transport, codec=lambda got: got,
            # raise 模式全缺才抛 EmptyResult；skip/report 全缺也原样回空容器
            empty_msg=("get_quotes 全部 %d 个代码服务端都未返回" % len(pairs))
                      if mode == "raise" else None,
            judge=lambda _info: None,   # judge_quote 在 transport 内判（需 data_at）
            as_of_note="回包里没有 HqDate/HqTime，as_of 无法确定",
        ))
        # codec 给回的是 (out, as_of)；status 由 _fetch 经 judge(_info)=None 置 None ——
        # 但 provenance 已在 _finish_series 盖过。这里把**真** status 补盖回去。
        status, got = verdict_box[0]
        if status is not None:
            out.provenance = out.provenance._replace_for(
                status=(status.value if isinstance(status, Status) else status))
        if mode != "raise":
            # 只在非默认模式下动出处：`raise` 路径的 provenance 必须与旧版同构
            # （黄金样本钉着它），不允许因为"顺手多写两个键"就抖一下。
            missing = resolve_missing(pairs, got, on_missing=mode,
                                      warn_msg=None if out else
                                      "get_quotes 全部 %d 个代码服务端都未返回" % len(pairs))
            out.provenance = out.provenance.with_extra(
                requested=len(pairs), returned=len(out), missing=missing)
        return out

    def get_name(self, symbol: str | tuple, market: int | None = None,
                 **kwargs) -> str:
        """**代码 → 名称**（`PBHQInfo`）。`symbol` 可给 `'880903'` 或 `('sh','600519')`。

        ```python
        c.get_name("880903")          # '水产品'
        c.get_name("600519")          # '贵州茅台'
        c.get_name("899050")          # '北证50'
        ```

        库原来没法把 `880903` 还原成名字（只能反查板块清单）；这条命令补掉了。
        `market` 不给就按 `symbols.market_by_code()` 推断；`000680` 这类两义代码可显式指定
        （市场 1 = 科创综指、市场 0 = 山推股份）。

        ⚠️ 名称**原样返回**，不做 strip/规范化（`万 科Ａ` 中间有空格、`Ａ` 是全角）。
        要批量取名称请用 `get_quotes`（一次几十个），本方法一次只能一只。
        """
        from .._engine import hq_extra as _x

        if market is None:
            self._check_symbol(symbol)
        else:
            symbols.parse(symbol)      # 位数/期货照旧校验；显式 market 不算两义
        return _x.name_of(symbol, market)

    def get_block_data(self, block: str, spec: str = "RN,0,2",
                       field2: int = 999) -> Table:
        """**块数据**（`PBXmlBlock`）：给块名 + 取数规格，服务端回一批 JSON 行。

        `spec` = **`"类别,级别,起始,数量"`**（后两位是本机实测定下来的）：
        `"HY,1,0,10"` = 行业块、1 级、从第 0 行起、要 10 行。

        实网验证过的块名（**块名是服务端页面配置下发的，不是通用常量**）：

        | 块名 | 典型 spec | 内容 |
        |---|---|---|
        | `MStock_ZLJX_ADDE_R` | `HY,1,0,N` | 行业块（`1`/`881218`/`汽车零部件`/价格…） |
        | `MStock_JCXH_ALL` | `RN,0,0,N` | 个股 + 选股策略标签 |

        ⚠️ **单页上限 100 行**（要 150/227 都只给 100）；要取全用 `get_block_rows()`。
        ⚠️ 只有前 3 列确认含义：`market` / `code` / `name`；第 4 列起是价格量额，
        **含义未定**（疑似 现价/昨收/涨跌额/成交额），所以列名只给 `c3`…，原值一个不丢。
        """
        from .._engine import hq_extra as _x

        def codec(got):
            _blk, _blk_status, rows = got
            n = max((len(r) for r in rows), default=0)
            cols = ["market", "code", "name"] + ["c%d" % i for i in range(3, n)]
            return cols, rows

        # ⚠️ 服务端回包里的 `status` 是**块状态**（协议字段），语义层的 `status`
        # 是**时效四态** —— 两个同名不同义的东西绝不能共用一个键，所以改叫 `block_status`。
        return self._fetch(self._FetchSpec(
            cmd="HQServ.PBXmlBlock", ctl=0x0E,
            transport=lambda: _x.block_data(block, spec, field2),
            codec=codec,
            empty_msg="",                      # 有列无行也原样回（历史行为）
            shape="table_empty_ok",
            as_of=None,
            as_of_note="PBXmlBlock 回包没有时间列，as_of 无法确定"
                       "（快照口径，按取数时刻看 fetched_at）",
            extra=lambda got: {
                "block": got[0], "block_status": got[1], "spec": spec,
                "field2": field2},
            notes="c3 起的列含义未定：服务端未给列名，这里只按位置命名",
        ))

    def get_block_rows(self, block: str, kind: str = "HY", level: int = 1,
                       max_rows: int = 200, field2: int = 0) -> Table:
        """块数据**按页取全**（`PBXmlBlock` 分页）→ `Table`。

        `spec` 的第 3/4 位就是「起始 / 数量」，所以翻页是服务端原生支持的，
        本方法只是把每页 100 行串起来。`max_rows` 是硬上限（防块名给错时打太多请求）。
        """
        from .._engine import hq_extra as _x

        def codec(rows):
            n = max((len(r) for r in rows), default=0)
            cols = ["market", "code", "name"] + ["c%d" % i for i in range(3, n)]
            return cols, rows

        return self._fetch(self._FetchSpec(
            cmd="HQServ.PBXmlBlock", ctl=0x0E,
            transport=lambda: _x.block_rows(block, kind=kind, level=level,
                                            max_rows=max_rows, field2=field2),
            codec=codec,
            empty_msg="块 %s 一页都没取到（kind=%s level=%d field2=%s）"
                      % (block, kind, level, field2),
            as_of=None,
            as_of_note="PBXmlBlock 回包没有时间列，as_of 无法确定"
                       "（多页拼接，各页取数时刻不同；按取数时刻看 fetched_at）",
            extra={"block": block, "kind": kind, "level": level,
                   "field2": field2},
            notes="c3 起的列含义未定：服务端未给列名，这里只按位置命名",
        ))

    def get_samples(self, symbols_: Iterable[str | tuple] | str | tuple,
                    batch: int = 15) -> Table:
        """**批量抽样行情**（`PBSampleMore`）：一次几十个代码的紧凑快照。

        只在"要极省流量 / 大批量"时用它 —— 同样传一批代码，
        `get_quotes`（`PBCombHQ`）回的是**列名 + 字符串值**，好解析得多。

        能锚定的只有 `pre_close`（= `field6`，与 `get_boards` 的 CLOSE 一字不差）；
        剩下的 float32 **列序至今没锚定、个数还会变**（`count` 字段声明 60，
但实测返回 9 / 11 / 13 个，随盘中推进增长 —— 2026-10-27），所以列名就是 `f0`..`fN`，
        **不是** high/low/volume —— 别自己脑补（04 文档 §3.1 给了锚定方法）。
        """
        from .._engine import hq_extra as _x

        for one in symbols.iter_symbols(symbols_):
            self._check_symbol(one)          # 位数/期货/两义：进网络之前就拦

        def codec(items):
            n = max((len(d["floats"]) for d in items), default=0)
            cols = ["code", "pre_close"] + ["f%d" % i for i in range(n)]
            rows = []
            for d in items:
                # ⚠️ 拿不到就是 `None`，**不许** `or 0.0`：0.0 是"昨收 0 元"这个**假事实**，
                # 会让下游算涨跌幅时正好除零/得出 ±100%。红线：unknown ≠ 0。
                row = {"code": d["code"], "pre_close": d["pre_close"]}
                for i, v in enumerate(d["floats"]):
                    row["f%d" % i] = v
                rows.append(row)
            return cols, rows

        return self._fetch(self._FetchSpec(
            cmd="HQServ.PBSampleMore", ctl=0x0E,
            transport=lambda: _x.samples(symbols_, batch=batch),
            codec=codec,
            as_of=None,
            as_of_note="PBSampleMore 回包没有时间列，as_of 无法确定（快照口径）",
            notes="f0.. 的列序未锚定，别当 high/low 用：服务端未给列名",
        ))

    def get_intraday_samples(self, symbols_: Iterable[str | tuple] | str | tuple,
                             count: int | None = None) -> Table:
        """**分时点位抽样**（`HQServ.PBSample`，ctl `0x11`）—— 逐分钟点位数组。

        与 `get_samples()` 的区别（名字像，命令完全不同）
        ------------------------------------------------
        | | 本方法 `PBSample` | `get_samples()` `PBSampleMore` |
        |---|---|---|
        | 回什么 | **一只一条**，`field8` = 当日**点位数组** | 一批，`field8` = 稀疏抽样数组 |
        | 点位上限 `field5` | **240**（逐分钟） | 60 |
        | 列义 | ✅ 已锚定（见下） | ❌ 未锚定（`f0..fN`） |

        ```python
        t = c.get_intraday_samples(["999999"])
        t.cols
        # ['code', 'market', 'total_points', 'pre_close', 'n_points', 'points']
        r = t.rows[0]
        len(r["points"]), r["points"][-1]     # 139, 3646.048
        ```

        `points` 的语义**已锚定**（2026-10-23 抓包，三条独立证据）
        ------------------------------------------------------
        1. **逐点，不是等距抽样**：`n_points`（`field7`）**恒等于** `len(points)`
           （25/25 帧，无一例外）。若是抽样，服务端不会声明"我给你 N 个点"再恰好给 N 个。
        2. **值对得上**：`pre_close`（`field6`）`= 3658.0256`，与同抓包
           `PBCombHQ(999999)` 的 `CLOSE = 3658.03` 一致；`points[-1] = 3646.048`
           落在同刻 `PBCombHQ(999999).NOW` 的两条读数之间（`#165=3645.42` /
           `#398=3646.30`），`points` 的 `max = 3649.834` 与稍后一条 `NOW = 3649.84`
           完全吻合。
        3. **时刻轴对得上**：`n_points = 139` 与同一抓包里 `PBSdstat(minute)` 的行数
           **139** 完全相同，而 13:18 已走过的分钟数正是 121（上午）+ 18（下午）= 139。
           同刻 `PBZST(880005)` 有 140 行（`Minute` 570…799）= 139 + 1 分钟。

        ⚠️ **为什么没用 `PBZST` 做值锚**（Lead 原本的设想）：抓包里 `PBZST` 全是
        `880005`（板块涨跌家数），**没有一条是 `999999`**，两者标的都不同，数值不可比。
        所以 `PBZST` 只用来校**时刻轴**（140 vs 139），值锚改由 `PBCombHQ` 承担。

        ⚠️ **实证范围只有指数（`999999`，market=1）**：抓包里 25 帧全是它。
        个股上的点数含义（是否也是"每分钟一点"、`field5` 是否仍是 240）**没有证据**，
        所以本方法对个股属于**实验性**：结构可信，语义待个股样本复核。

        ⚠️ `field7` 的语义**未定**：抓包发 `1` 却回 139 点，说明它**不是**行数上限。
        `count` 只是原样透传（`None` → 发 1，与抓包一致）；若你给了 `count`，
        **本地截尾**（保留最近 `count` 个点，与 `get_bars` 的 `count` 同口径），
        此时 `len(points) < n_points` 是正常的 —— `n_points` 永远是服务端声明值。

        参数：
            symbols_: `"999999"` / `["999999", "399001"]` / `(1, "999999")`；
                一律先过 `_check_symbol`（位数/期货/两义在发请求前就拒），逐只发一条请求。
            count: 本地保留最近多少个点；`None` = 全要（**不发额外参数**）。

        ⚠️ 成本：**一只一次调用**（没有批量参数 —— `PBSample` 的参数里只有一个代码位）。
        无数据 / 一只都没取到 → `raise errors.EmptyResult`（绝不返回空表冒充"没有数据"）。
        """
        from .._engine import hq_pb as _pb

        wanted = []
        for one in symbols.iter_symbols(symbols_):
            wanted.append(self._check_symbol(one))   # ← 必须在建连之前
        if not wanted:
            raise ValueError("get_intraday_samples 至少要一个标的")

        def transport():
            rows, missing = [], []
            for mkt, code in wanted:
                got = _pb.intraday_samples(code, market=mkt, count=count)
                if not got:
                    missing.append(code)
                    continue
                for d in got:
                    pts = d["points"] if d["points"] is not None else None
                    if pts is not None and count is not None and len(pts) > count:
                        pts = pts[-count:]              # 本地截尾：保留最近 count 点
                    rows.append({
                        "code": d["code"] or code,
                        # 市场取**服务端回的**（`field4`）；回包没给才用请求时的
                        "market": d["market"] if d["market"] is not None else mkt,
                        "total_points": d["total_points"],
                        "pre_close": d["pre_close"],
                        "n_points": d["n_points"],
                        "points": pts,
                    })
            return rows, missing

        def codec(got):
            return ["code", "market", "total_points", "pre_close",
                    "n_points", "points"], got[0]

        def notes(got):
            missing = got[1]
            note = ("逐分钟点位数组：n_points(field7) == len(points) 已实证"
                    "（逐点非抽样）；pre_close(field6) 与 PBCombHQ 的 CLOSE 一致；"
                    "field5=全天点数上限(240)。实证标的只有指数 999999，个股未复核")
            if missing:
                note += "；本次未返回的代码：%s" % ",".join(missing)
            return note

        return self._fetch(self._FetchSpec(
            cmd="HQServ.PBSample", ctl=0x11,
            transport=transport, codec=codec,
            empty_msg="PBSample 一只都没回数据（%s）：回包为空或不是预期结构。"
                      "该命令只对指数做过实证（999999），个股请先按 M6 报告的方法自验。"
                      % ",".join(c for _m, c in wanted),
            as_of=None,
            as_of_note="PBSample 回包没有日期/时间字段（只有 代码/市场/点数/昨收/数组），"
                       "as_of 无法确定（快照口径）；要日期请配 get_quotes 的 HqDate",
            extra=lambda got: {"count": count, "missing": list(got[1])},
            notes=notes,
        ))

    def get_board_stat(self, f3: int = -1, f5: int = 14, f2: int = 6) -> Table:
        """**板块成分统计**（`PBHYStat`）：七列 `Setcode/Code/Name/Now/Other/Close/XSFlag`。

        `f5` 选**视图**、`f3` 选**板块类别**（两种视图下都生效）—— 2026-10-27 实网扫描定出
        （`f3` 从 -1 扫到 8 的对照表见 `docs/VERIFICATION.md`）：

        - `f5=0` → 12 行**纯板块列表**，`f3` 决定整张表的类别；
        - `f5=14`（默认）→ 板块行 + 一只成分行**交替**；`f3` **仍生效，但只影响尾部**：
          前 8 行（4 组）是各 `f3` 共有的头部榜单，**第 9 行起按类别分叉**
          （实测 `f3=-1` → 连续亏损 / 微小盘股；`f3=3` → 新材料 / 低空经济；
          同一 `f3` 连发两次结果一致，差异确实来自 `f3`）；
        - `f3` 类别：`-1/0/6/8`=行业三级、`1`=行业(按涨幅)、`3`=概念、
          `4`=特色/资金榜单(昨日连板等)、`5`=地区、`7`=一级行业、`2`=空包。

        ⚠️ `Other` 列**不定名**：量纲随 `f5` 变（`f5=0` 是 ±0.1 量级；`f5=14` 板块行是大整数、
        成分行恒 0.000）。按 `Other` 原样取，别当市值/成交额。

        请求里**没有板块代码位**，所以本方法只能按"类别"取列表、按默认视图取"板块+首只成分"；
        要按板块代码取成分请用 `get_board_members(board)`（走 `zttz_xggp`）。
        """
        from .._engine import hq_extra as _x

        return self._fetch(self._FetchSpec(
            cmd="HQServ.PBHYStat", ctl=0x0E,
            transport=lambda: _x.board_stat(f2=f2, f3=f3, f5=f5),
            empty_msg="PBHYStat 没返回数据（f3=%s f5=%s）" % (f3, f5),
            as_of=None,
            as_of_note="PBHYStat 回包没有时间列，as_of 无法确定（快照口径）",
            extra={"f3": f3, "f5": f5},
            notes="f5=视图(0=纯板块列表/14=板块+成分交替)；f3=类别"
                  "(f5=14 时只影响第 9 行起的尾部)；Other 量纲未定，"
                  "f3 取值含义见 docs/VERIFICATION.md",
        ))

    # ── 期权 T 型报价（2026-10-29 抓包打通；旧台账写的是"无通道"，已推翻）────

    def option_underlyings(self) -> list[dict]:
        """期权标的列表（`PBQQUnderly2`）→ `[{"market","code","name"}]`。

        实测 9 个：`510050/510300/510500/588000/588080`（沪, market=1）与
        `159901/159915/159919/159922`（深, market=0）。

        无参命令（请求体 8 字节常量），所以随时能要一份"当前可交易的期权标的"。
        """
        from .._engine import hq_extra as _x
        return _x.option_underlyings()

    def option_months(self, underly: str) -> dict:
        """某标的的期权月份（`PBQQMonth`）→ `{"count","months","expires"}`。

        `months` 是 `YYYYMM` 整数（`2611` = 2026 年 11 月），
        `expires` 是 `YYYYMMDD` 到期日，两者一一对应。
        """
        from .._engine import hq_extra as _x
        return _x.option_months(underly)

    def get_option_chain(self, underly: str = "510050",
                         month: int | None = None) -> Table:
        """期权 T 型报价链（`PBQQTXCode2`）→ `Table`，每行一个行权价档位。

        列：`Strike` / `CallCode` / `CallName` / `PutCode` / `PutName`。
        `month=None` 取最近月份（先发一次 `PBQQMonth`）。

        ```python
        t = c.get_option_chain("510050")
        t.rows[0]        # [2.65, '10012637', '50ETF购11月2650', '10012638', '50ETF沽11月2650']
        ```

        ⚠️ 这里给的是**合约代码/名称**，不是行情。要行情再
        `c.get_quotes(["8:10012637"])`（市场号 8 = 期权，2026-10-29 实证）。
        ⚠️ 名称是服务端拼的（`购/沽` + `11月` + 行权价×1000），
        可以用来交叉核对 `Strike` —— 两者对不上时以代码为准。
        """
        from .._engine import hq_extra as _x

        return self._fetch(self._FetchSpec(
            cmd="HQServ:PBQQTXCode2", ctl=0x0E, shape="table",
            transport=lambda: _x.option_chain(underly, month),
            codec=lambda got: got,
            empty_msg="%s %s 没有期权链（标的不支持期权？）" % (underly, month),
            as_of=None,
            as_of_note="PBQQTXCode2 回包没有时间字段，as_of 无法确定（快照口径）",
            extra={"underly": underly, "month": month,
                   "option_market": 8},
            notes="Strike 是 f32 行权价；名称里的数字是 行权价×1000",
        ))

    def get_market_page(self, market: int = 6, offset: int = 0,
                        page_size: int = 50, cols: list[str] | None = None) -> list[Quote]:
        """市场行情**一页**（`PBMultiHQ`），返回 `list[Quote]`。

        2026-10-25 解构结论：`PBMultiHQ` = 「按涨幅排序、可按市场码过滤、可翻页的
        市场行情列表」。**不是按代码取**，也**没有五档**。

        参数
        ----
        market : int
            `field4` 市场/品种码（**不是 setcode**）：
            `0` 科创 / `1` 沪B / `2` 创业 / `3` 深B / `4`,`5` 债券 / **`6` 全部A股** / `7` B股。
        offset : int
            `field6` 偏移，**单位=行**，窗口 `[offset, offset+page_size)`。
            实测 `offset=0` 与 `offset=50` 的代码零重叠 → 翻页有效。
        page_size : int
            `field7`，返回**至多** `page_size` 行；`>80` 封顶 80。
            ⚠️ **部分「(列集合, page_size)」组合服务端会稳定回 0 行**，规律未定论：
            跟列数有关、**也跟具体列名有关**，**不是「列数 × ps」的单调函数**
            （同为 4 列、同为 ps=18，含 `BELONGHY` 有数据、含 `VAR0404` 回空；
            且重复请求结果一致 → 确定性行为，不是偶发空包）。
            所以这里**不设硬下限**：0 行会把 `page_size` 翻倍重试（封顶 80、最多 5 次），
            **实际返回行数可能多于你给的 `page_size`** —— 以 `len(返回值)` 为准。
        cols : list[str] | None
            `field2` 要返回哪些**列名**；`Code`/`Setcode` 由服务端自动补。
            **默认 5 列**：`NOW/CLOSE/NAME/AMOUNT/VOL`（2026-10-27 从 3 列改过来，
            所以默认调用 `Quote.amount`/`Quote.vol` 就有真值）。
            显式传 `cols=` 会**完全覆盖**默认值 —— 传 `hq_pb.MULTIHQ_COLS_CAPTURE`
            可回到 2026-10-26 抓包原样的 3 列形态。

        ```python
        page = c.get_market_page(market=6, page_size=50)
        print(len(page), page[0].code, page[0].name, page[0].price)
        print(page[0].vol, page[0].amount)   # 默认就**有真值**（手 / 元）
        ```

        ⚠️ `VOL`/`AMOUNT` 两列**会进 `Quote`**（2026-10-27 修掉的 bug）：
        以前这两列即使回了、值也已经在 `raw` 里，旧代码也没往 `Quote` 传 ——
        于是 `Quote.amount` 对外恒 `0.0`，真值只能自己去翻 `raw`（"数据在手里却报假值"）。
        现在：**列在就如实填（含真值 0），列不在就是 `None`**（不是 `0.0`）。
        `VOL` 单位与 `get_quotes` 一致，都是**手**（实测 2026-10-27：688252
        `vol=82823` 手 ×100×21.95 ≈ 1.82 亿，与同行 `AMOUNT=176,519,296` 同口径，偏差 3%）。

        每个请求都过进程级闸门 `pacer`（`PB*` 走 `datacenter._send`，不经过 `Session`，
        不主动开口就等于绕过限流）。翻倍重试时**每次尝试都单独过闸门**。

        语义层（阶段 1）：返回 `Quotes`（`list` 子类），`provenance` 带 `status` /
        `fetched_at` / 来源 / `elapsed` / `fetch_clock`。⚠️ `PBMultiHQ` 的列里
        **没有时间字段**，所以 `as_of` 是 `None`（不拿 `fetched_at` 冒充数据时刻），
        原因写在 `as_of_note`；`status` 本身已经是保守值，删掉 `as_of_note`
        也不影响"能不能拿这批数下结论"。
        """
        from .._engine import hq_pb

        def transport():
            cols_, rows = hq_pb.get_market_page(market=market, offset=offset,
                                                page_size=page_size, cols=cols)
            out = Quotes()
            for r in rows:
                out.append(_quote_from_page_row(r, market))
            return out

        return self._fetch(self._FetchSpec(
            cmd="HQServ.PBMultiHQ", ctl=0x12, shape="series",
            transport=transport,
            empty_msg="PBMultiHQ market=%s offset=%s 返回 0 行（起始页大小 %s，"
                      "已翻倍重试到 %d 仍空）。"
                      "常见原因：列数太少导致「列数×page_size」低于服务端下限，"
                      "或该市场码无数据。可加大 cols 或 page_size 再试。"
                      % (market, offset, page_size, hq_pb.MAX_PAGE_ROWS),
            judge=lambda info: timeliness.judge_intraday(
                info, cutoff=timeliness.CLOSE_CUTOFF),
            as_of=None,
            as_of_note="PBMultiHQ 回包无时间列（NOW/CLOSE/NAME/AMOUNT/VOL…），"
                       "as_of 无法确定；要看取数时刻请用 fetched_at",
        ))

    def get_universe(self, market: int = 6, max_pages: int = 20,
                     page_size: int = 50) -> list[Quote]:
        """按市场**翻页枚举**行情列表（`PBMultiHQ` 多次调用），返回去重后的 `list[Quote]`。

        ```python
        uni = c.get_universe(market=6, max_pages=5)      # 最多 5 页
        print(len(uni), uni[0].code, uni[-1].code)
        ```

        退出条件（任一满足即停）：
          1. **后续页**取到 0 行（`get_market_page` 抛 `EmptyResult` → 当"到底了"）。
             ⚠️ **第一页就 0 行不算到底，直接抛错** —— 那说明参数/列数配错了，
             静默 break 会变成"少拿数据还不报错"（这正是本库的红线）。
          2. **本页没有带来任何新代码**（服务端没按 offset 挪窗口 —— 同时也是无进展保护）；
          3. 本页不足 `page_size` 行（已到末页）；
          4. 达到 `max_pages` 上限（**硬保护，绝不无限请求**）。

        ⚠️ 本方法**不接 `cols`**，每页都走 `get_market_page` 的默认列
        （2026-10-27 起是 5 列 `NOW/CLOSE/NAME/AMOUNT/VOL`），所以返回的 `Quote`
        **默认就带 `vol`/`amount`**（手 / 元）。想改变列集合请直接用 `get_market_page(cols=...)`。

        ⚠️ 只能保证**不重复**，不能保证**不遗漏**：
        `PBMultiHQ` 是按**涨幅排序**的列表，**盘中排序会漂移**，所以翻页接缝不可能严格对齐 ——
        某只票在一页之间从第 50 名跳到第 40 名，就会被跳过。
        这也意味着 `get_universe()` **不是完整证券代码表**，只是"当前可枚举到的行情列表"。
        ⚠️ 每页 1 次请求、每页各过一次闸门：**实测 3 页 6.60 秒**（2026-10-26，含 TCP 复用），
        即约 2.2 秒/页 → `max_pages=20` 约 **44 秒**。
        （D2 修复前是 8.36 秒/页，20 页要 167 秒 —— 那会儿写 44 秒是错的。）
        若某次因 0 行触发翻倍重试，会额外消耗 1~4 次。

        语义层（阶段 1）：返回 `Quotes`（`list` 子类），`meta` 带 `status` /
        `fetched_at` / `source` / `elapsed` / `pages`。
        ⚠️ 多页之间本来就有时间差，`as_of` 记 `None` 并附说明（见 `get_market_page`）。
        """
        stats_box: list = []          # transport 闭包里回填翻页统计

        def transport():
            pairs, stats = _core.paginate(
                lambda off: self.get_market_page(market=market, offset=off,
                                                 page_size=page_size),
                page_size=int(page_size), max_pages=int(max_pages),
                key=lambda q: (q.market, q.code))
            stats_box.append(stats)
            return Quotes(pairs)

        out = self._fetch(self._FetchSpec(
            cmd="HQServ.PBMultiHQ", ctl=0x12, shape="series",
            transport=transport,
            judge=lambda info: timeliness.judge_intraday(
                info, cutoff=timeliness.CLOSE_CUTOFF),
            as_of=None,
            as_of_note="按 offset 翻页拼接：各页取数时刻不同，as_of 无法用一个时刻表示",
        ))
        # ── 封顶必须**显式**（阶段 3）────────────────────────────────────
        # 历史缺陷：默认 max_pages=20 × page_size=50 = 最多 1000 只，而 market=6
        # 全量约 5577 只 —— 于是 1000 只被当成"全量"交给了调用方。方向是"少给还
        # 不报错"，正是本库红线。现在封顶写进 provenance，并给成本与出路。
        stats = stats_box[0]
        out.provenance = out.provenance.with_extra(
            pages=stats["pages"], truncated=bool(stats["truncated"]),
            rows=stats["rows"],
            estimated_cost_seconds=_core.estimate_cost(
                stats["pages"], gap=getattr(getattr(self, "_pacer", None), "gap", 2.2)))
        if stats["truncated"]:
            note = (
                "⚠️ 已达 max_pages=%d 上限（本次 %d 页 / %d 条），**后面还有没取的**："
                "服务端**没有**封顶，封顶是本方法的参数。`market=6` 全量约 5577 只，"
                "`page_size=80` 需 `max_pages>=70`、实测约 158.6 秒。"
                "要全量请用 `iter_universe()`（可边取边停），或显式调大 max_pages。"
                % (int(max_pages), stats["pages"], stats["rows"]))
        else:
            note = (
                "已翻到末页（本次 %d 页 / %d 条），没有再被截断。"
                "⚠️ 仍需注意：`PBMultiHQ` 是按涨幅排序的列表，盘中排序会漂移，"
                "翻页接缝可能漏票 —— 本方法**不保证不遗漏**。" % (stats["pages"], stats["rows"]))
        out.provenance = out.provenance.with_notes(note)
        return out

    def iter_universe(self, market: int = 6, page_size: int = 80,
                      max_pages: int | None = None) -> Iterator[Quote]:
        """**逐页取全的生成器**：一枚一枚 `Quote` 交出去，边取边给。

        ```python
        for q in c.iter_universe(market=6, page_size=80):     # max_pages=None = 翻到底
            print(q.code, q.name)
        ```
        与 `get_universe` 的关系
        ------------------------
        同一个翻页内核（`_core.iter_pages`），差别只在"什么时候交给人"：

        | | `get_universe` | `iter_universe` |
        |---|---|---|
        | 返回 | 一次性 `Quotes` | 生成器（逐个 yield） |
        | 默认封顶 | `max_pages=20`（≈1000 只，**会 `truncated`**） | `None`（翻到底） |
        | 适用 | 要一小批、要 `meta` 快照 | 要全量、或"取到够就停" |

        **为什么生成器是对的默认**：`market=6` 全量 ≈ 5577 只 / 70 页 / ≈158 秒。
        先攒成一个 5577 元素的列表再返回，等于强迫调用方为"随时可以不要"的部分付满等待。

        ⚠️ 取到的每一条都在**取它的那一刻**才拿到 —— 所以这里**不提供**
        `Quotes.provenance` 快照（生成器无法在"结束时"再回头改已 yield 出去的东西）。
        要 `status`/`as_of`/`truncated` 这类整体口径请用 `get_universe`，或每页自行
        `get_market_page`。两个通道的 `as_of` 都是 `None`（多页时刻不同）。
        """
        yield from _core.iter_pages(
            lambda off: self.get_market_page(market=market, offset=off,
                                             page_size=page_size),
            page_size=int(page_size), max_pages=max_pages,
            key=lambda q: (q.market, q.code))
