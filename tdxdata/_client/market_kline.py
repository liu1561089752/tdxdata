# -*- coding: utf-8 -*-
"""K 线 / 分钟线 / 期货 / 逐笔 / 指标 / 涨跌家数 / 涨跌停 —— `_KlineMixin`（v0.4 T20）。

全部经 `_fetch()` 管道（PB 通道 + 数据中心 JSON 混合），行解析与周期映射用的纯函数
在 `_client/helpers.py`。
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
    _INTRADAY, _PERIOD_DEAD, _PERIOD_STR, _adjust_code, _bar_as_of, _breadth_unknown_msg,
    _collect_ticks, _f, _hhmm, _indicator_columns, _num_or_none, _vol_to_hand
)


class _KlineMixin:
    """mixin: _KlineMixin"""

    # ── 行情 ──────────────────────────────────────────────────────────────

    def get_bars(self, symbol: str | tuple, period: str = "day", count: int = 120,
                 adjust: Adjust | str = Adjust.NONE) -> list[Bar]:
        """K 线。`period` 接受 `"day"/"week"/"60m"/"month"…` 或 `KlinePeriod`。

        参数
        ----
        count : int
            要多少根。**超过单页上限 416 会自动翻页**（服务端 `offset` 翻页，对外不暴露该参数）。
        adjust : Adjust | str
            **真复权，服务端算好给**（`PBFXT` 的 `field8`，2026-10-25 实测）：

            | 传什么 | field8 | 效果（600519 日线实测） |
            |---|---|---|
            | `Adjust.NONE` / `"NONE"`（默认） | 1 | 原始价，最新一根 1335.00 |
            | `Adjust.QFQ` / `"QFQ"` | 3 | 前复权：最新一根仍 1335.00，历史价被调整 |
            | `Adjust.HFQ` / `"HFQ"` | 2 | 后复权：最新一根 9311.23（×6.97） |

            每根 `Bar.adjust` 会标明本根用的口径。
            ⚠️ 只接受 `Adjust` 枚举或这三个字符串名 —— **裸 `int` 会被拒绝**，
            因为 `Adjust.QFQ == 1` 而协议 `1` 表示"不复权"，猜错就是把复权价当原始价用。

        单位
        ----
        价格元、`amount` 元、分钟线的 `time` 为 `HH:MM`。

        ⚠️ **`vol` 的单位随周期/品种变**（2026-10-26 手机通达信实测）：

        | 周期 / 品种 | `vol` 单位 |
        |---|---|
        | 日线 · 股票/ETF | 股 / 份 |
        | 日线 · 可转债 | 手 |
        | 周线 / 月线 | **手** |
        | 指数 | **手** |
        | 1/5/15/30/60 分钟 | 股 |

        ⚠️ **以上是服务端的"原始"差异，不是本方法返回的单位。**
        2026-10-27 起 `Bar.vol` **对外恒为「手」**：`stock` 的日线/分钟线 ÷100，
        周/月线本来就已是手；`可转债 / 回购 / 指数 / 板块` 日线本来就是手，
        而它们的**周/月线**在服务端是"日线值 ÷ 100"，所以 ×100 换回手。
        原始值完整保留在 `Bar.raw["Volume"]`（**那里仍是服务端原单位**）。
        ⚠️ 指数/板块**分钟线**的原始 `vol` 是 `amount/100` 派生值（不是真实成交量），
        这里不做换算，详见 `_vol_to_hand` 的实测表。

        语义层（阶段 1）
        ----------------
        返回 `Bars`（`list` 子类，`isinstance(x, list)` 仍为真），`meta` 里带
        `as_of`（末根的日期/时间）、`status`（`final`/`provisional`）、
        `provisional`（末根是否盘中未定稿）、`fetched_at`、`source`、`elapsed`。
        每根 `Bar.provisional` 都**逐根**判（历史根恒 `False`）。
        判定口径见 `tdxdata/timeliness.py`；`status=final` 只表示**日线口径定稿**
        （不含盘后固定价格交易，见该模块头）。

        ⚠️ **非价格序列会被拒绝（阶段 2 的破坏性变更，故意如此）**
        --------------------------------------------------------
        `880005`（涨跌家数）/ `880006`（停板家数）/ `880866`（近期新低）/
        `880641`（历史新低）这 4 个代码走的是同一条 `PBFXT`，返回形状也是同样的
        `open/high/low/close` —— 但**它们是家数或指标点位，不是价格**。
        以前本方法照价格返回，于是"880005 收盘 1317.00"这种读数会被当成点数用
        （实际是上涨家数 1317 家），足以毁掉任何基于价格的结论。

        现在命中这 4 个代码会抛 `errors.NotSupportedError` 并给出指路文案
        （价格 → 本方法；广度 → `get_breadth()`）。**零网络调用**：拦在发请求之前。

        ⚠️ **不是按 `880`/`881` 前缀拒绝**：`880903`/`880952`/`881007` 等是**真价格**
        的板块指数，照常可用。判据只有一处：`series_kinds.NON_PRICE_SERIES`
        里登记过且实证过的代码（未登记的一律不猜）。
        """
        market, code = self._check_symbol(symbol)
        spec = series_kinds.get_spec(code)
        if spec is not None:
            # 必须在发请求**之前**拦（零网络 —— 见 tests/test_series_kinds.py 的计数断言）
            raise errors.NotSupportedError(series_kinds.render_redirect(spec))
        return self._fetch_bars(symbol, period=period, count=count, adjust=adjust)

    def _fetch_bars(self, symbol, *, period="day", count: int = 120,
                    adjust: Adjust | str = Adjust.NONE) -> Bars:
        """`get_bars` 的**取数本体**（不含"非价格拒绝"那道闸）。

        单独拆出来的唯一原因是 `get_breadth()` 要复用同一条取数路径
        （同一套翻页、复权、`vol` 归一化、逐根 `provisional`），但它取的**就是**
        被 `get_bars` 拒绝的那批代码。拆函数比加一个 `allow_non_price=True`
        私有开关更干净：公开签名上一个可疑参数都不多。
        """
        from .._engine import hq_pb

        per = self._period_str(period)
        # 这里用**纯函数** `symbols.parse`，不再 `_check_symbol`：
        # 两个调用方（`get_bars` / `get_breadth`）都已经在入口处做过策略性提醒/拒绝，
        # 本体再提醒一次就会让**一次调用收到两条同义警告**（实测：`get_bars("000300")`
        # 曾 warn 两遍）。校验责任在入口，本体只负责解析。
        market, code = symbols.parse(symbol)
        adj_code, adj_name = _adjust_code(adjust)

        want = int(count)
        if want < 1:
            raise ValueError("count 必须 ≥ 1（收到 %r）" % (count,))
        page = hq_pb.MAX_ROWS

        def transport():
            if want <= page:
                _c, rows = hq_pb.get_bars(code, period=per, count=want,
                                          adjust=adj_code, market=market)
            else:
                # 多页：offset 往回翻更早的数据，每页按时间升序 → 前插保持整体升序
                rows, off = [], 0
                while len(rows) < want:
                    _c, part = hq_pb.get_bars(code, period=per, count=page,
                                              offset=off, adjust=adj_code,
                                              market=market)
                    if not part:
                        break
                    rows = part + rows
                    off += len(part)
                    if len(part) < page:
                        break
                rows = rows[-want:]

            info = self._now()
            out = Bars()
            # DEF-011 终局（2026-10-28 用户拍板）：「服务端没给这列 / 解析不出」= `None`
            # （unknown ≠ 0 红线）；服务端明确给 0 → 0.0。判别**按原始行 dict 的键存在性**
            # （`key in r`），不是只看值 —— 这样"列不在"与"列在但值 0"才分得开。
            missing_cols: set[str] = set()
            for r in rows:
                vol_raw = _num_or_none(r, "Volume")
                amount_raw = _num_or_none(r, "Amount")
                for col, v in (("Volume", vol_raw), ("Amount", amount_raw)):
                    if col not in r:
                        missing_cols.add(col)
                    elif v is None:
                        # 列在但解析不出（""/None）：unknown 也归 None，`raw` 里留原样可查
                        missing_cols.add(col)
                bar = Bar(
                    market=market, code=code,
                    date=str(r.get("Data", "")),
                    open=_f(r.get("Open")), high=_f(r.get("High")),
                    low=_f(r.get("Low")), close=_f(r.get("Close")),
                    # 出口统一成"手"（2026-10-27 口径变更，实测表见 _vol_to_hand）
                    vol=_vol_to_hand(vol_raw, code, per),
                    amount=amount_raw,                    # 元，各品类各周期一致（实测）
                    period=per,
                    time=_hhmm(r.get("Second")) if per in _INTRADAY else "",
                    raw=dict(r),
                    adjust=adj_name,
                )
                # 列在但值是 ""/None 的情况已在前置循环处理（解析不出 → None）
                # 逐根判（不是只判末根）：历史根恒 FINAL，当根按 CLOSE_CUTOFF/周期结束时刻
                bar.provisional = (timeliness.judge_bar(bar, server_now=info)
                                   is Status.PROVISIONAL)
                out.append(bar)

            last = out[-1] if out else None
            status = (timeliness.judge_bar(last, server_now=info)
                      if last is not None else None)
            extra = {"provisional": status is Status.PROVISIONAL}
            if missing_cols:
                # DEF-011：缺列是**事实**，记进 extra（键名非空时才写，
                # 省得每份样本平白多一个键）
                extra["missing_cols"] = sorted(missing_cols)
            as_of = _bar_as_of(last) if last is not None else None
            return out, as_of, status, extra

        def codec(got):
            return got[0], got[1]

        verdict_box: list = []                    # transport 回填 (status, extra)

        def spy(got):
            verdict_box.append((got[2], got[3]))
            return got[0], got[1]

        out = self._fetch(self._FetchSpec(
            cmd="HQServ.PBFXT", ctl=0x0E, shape="series",
            transport=transport, codec=spy,
            empty_msg="%s %s K线无数据" % (symbol, per),
            judge=lambda _info: None,   # judge_bar 在 transport 内逐根判（需 bar 对象）
            as_of_note="as_of 取末根 bar 的日期/时间（服务端数据自带），"
                       "不是取数时刻；取数时刻见 fetched_at",
        ))
        # codec 已盖 as_of；真 status/extra 在这里补盖（judge_bar 需要 bar 对象，
        # `_fetch` 的 judge(info) 形态表达不了"逐根判"，所以走 transport 内判）。
        status, extra = verdict_box[0]
        if status is not None:
            out.provenance = out.provenance._replace_for(
                status=(status.value if isinstance(status, Status) else status))
        out.provenance = out.provenance.with_extra(**extra)
        return out

    def get_breadth(self, code: str | tuple, count: int = 120,
                    adjust: Adjust | str = Adjust.NONE) -> Table:
        """**广度 / 统计序列**（涨跌家数、停板家数、新低点位…），返回命名字段的 `Table`。

        ```python
        t = c.get_breadth("880005", count=5)
        t.cols
        # ['date', 'series', 'series_name', 'down_count', 'total', 'flat_count',
        #  'up_count', 'provisional']
        t.rows[-1]["up_count"]      # 上涨家数（不是「收盘价」）
        ```

        为什么要有它：`880005` 这类代码的 `open/high/low/close` **不是价格**
        （是四个家数），继续用 `.close` 读会得到"收盘 1317.00"这种荒谬结论。
        本方法把列名改成**语义正确的名字**，并且**不再暴露 `.close` 语义**。

        只接受登记表里的代码
        --------------------
        登记表 = `tdxdata/series_kinds.NON_PRICE_SERIES`（**只登记已实证的 4 个**：
        `880005` 涨跌家数 / `880006` 停板家数 / `880866` 近期新低 / `880641` 历史新低）。
        未登记的代码 → `errors.NotSupportedError`，消息里列出这 4 个并指路原始通道。
        **绝不用"位置猜含义"**：OHLC 在不同代码上可能是价格、家数或点位，
        猜错就是把一个数当另一个量用，比报错糟糕得多。

        返回结构（**形状已冻结，改动要同步 fixture-keeper 的样本**）
        ----------------------------------------------------------
        `Table`，`cols = ["date", "series", "series_name"] + [该 spec 的字段（固定顺序）]
        + ["provisional"]` —— `provisional` 放**最后一列**（不是插在数值列前）：
        它是**数据信号**（当根未定稿），放进 `cols` 才能 `df[df.provisional]` 直接用；
        放最后是为了"以后再加数值列也不会把它挤到中间"。

        行里另带一个**非列**辅助键 `raw`（服务端原始字段一个不丢，单位仍是服务端原单位）。

        `Table.provenance` 含 `series` / `series_name` / `field_map`（extra）与口径 note（notes）/ `unavailable`
        （该序列**没有定义**的 `Bar` 字段）/ `period`，以及阶段 1 的
        `as_of` / `status` / `fetched_at` / `source` / `elapsed` / `fetch_clock`。
        行数不另给键：`len(t.rows)` 直接可得，多一个 `count` 只是多一处将来漂移的地方。

        ⚠️ **只支持日线，且没有 `period` 参数**（这是有意的显式拒绝）：
        这 4 个序列的"一天四个家数"就是日频语义，**分钟级的家数序列未实证**
        （`PBFXT` 的分钟周期对 880005 返回什么没有任何实测证据），所以不开放 ——
        而不是"接受一个 `period` 参数然后偷偷忽略它"。
        ⚠️ 无数据 → `raise errors.EmptyResult`（**绝不返回空表冒充"没有数据"**）。
        """
        # 先过标的校验：位数不对/期货形态要在"未登记"之前说清楚 ——
        # `get_breadth("00700")` 的真实原因是"5 位会补零命中别的标的"，
        # 而不是"这个广度序列没登记"（后者会让人以为只是缺个注册项）。
        _mkt, code = self._check_symbol(code)
        spec = series_kinds.get_spec(code)
        if spec is None:
            raise errors.NotSupportedError(_breadth_unknown_msg(code))

        bars = self._fetch_bars(code, period="day", count=count, adjust=adjust)
        if not bars:
            raise errors.EmptyResult("%s 广度序列无数据" % spec.code)

        cols = (["date", "series", "series_name"]
                + list(spec.fields.values())        # 固定顺序 = 登记表插入顺序
                + ["provisional"])                  # 末列：数据信号，不是元信息
        rows = []
        for bar in bars:
            row = {"date": bar.date, "series": spec.code, "series_name": spec.name}
            for bar_field, std in spec.fields.items():
                row[std] = getattr(bar, bar_field)
            row["provisional"] = bar.provisional    # 逐根：阶段 1 的判定口径
            row["raw"] = dict(bar.raw)
            rows.append(row)

        prov = bars.provenance          # 阶段 1 的 as_of/status/fetched_at/来源…
        if prov is not None:
            prov = prov.with_extra(
                series=spec.code,
                series_name=spec.name,
                field_map=dict(spec.fields),   # {"close": "up_count", ...} 原样
                period="day",                  # 数据来自哪个周期的凭据
            ).with_extra(                       # 值为 None 的键不收
                unavailable=series_kinds.unavailable_fields(spec) or [],
            ).with_notes(spec.note)
        else:
            prov = Provenance(fetched_at=datetime.now(), clock=ClockSource.LOCAL,
                              cmd="HQServ.PBFXT").with_extra(
                series=spec.code, series_name=spec.name,
                field_map=dict(spec.fields), period="day")
        return Table(cols=cols, rows=rows, cmd="HQServ.PBFXT", provenance=prov)

    @staticmethod
    def _period_str(period) -> str:
        """周期归一化：枚举/字符串 → 协议字符串。"""
        if isinstance(period, KlinePeriod):
            name = period.name
            if name in _PERIOD_DEAD:
                raise errors.NotSupportedError(
                    "周期 %s 在手机版 7615 无数据（实测返回 0 行）" % name)
            return _PERIOD_STR[name]
        s = str(period).strip().lower()
        if s in _PERIOD_DEAD.values():
            raise errors.NotSupportedError(
                "周期 %r 在手机版 7615 无数据（实测返回 0 行）" % s)
        if s not in _PERIOD_STR.values():
            raise errors.NotSupportedError(
                "周期 %r 不支持；可用：%s"
                % (s, " / ".join(sorted(set(_PERIOD_STR.values())))))
        return s

    def get_minutes(self, symbol: str | tuple) -> list[MinutePoint]:
        """当日分时（240 点）。7615 固定取当日，不接受日期参数。

        语义层（阶段 1）：返回 `Minutes`（`list` 子类），`provenance` 带
        `as_of`（服务器日期 + 末点 `HH:MM`）、`status`、`fetched_at`、来源、`elapsed`。
        ⚠️ 分时通道**回包不带日期**（只有 `HH:MM`），`as_of` 的日期部分来自服务器时刻
        —— `Provenance.clock` 会是 `SERVER` 还是 `LOCAL`，`LOCAL` 表示
        服务器时刻没取到（那时 notes 里有原因）。
        """
        from .._engine import hq_pb

        market, code = self._check_symbol(symbol)

        def transport():
            _c, rows = hq_pb.get_minutes(code, market=market)
            info = self._now()
            out = Minutes()
            for r in rows:
                m = int(_f(r.get("Minute"), 0))
                out.append(MinutePoint(
                    code=code, market=market,
                    time="%02d:%02d" % (m // 60, m % 60),
                    price=_f(r.get("Now")), avg_price=_f(r.get("Average")),
                    vol=_f(r.get("NowVol")), raw=r,
                ))
            return out, info

        def codec(got):
            out, info = got
            return out, "%s %s" % (info.at.date().isoformat(), out[-1].time)

        return self._fetch(self._FetchSpec(
            cmd="HQServ.PBZST", ctl=0x0E, shape="series",
            transport=transport, codec=codec,
            empty_msg="%s 当日无分时数据" % symbols.text_of(symbol),
            judge=lambda info: timeliness.judge_intraday(
                info, cutoff=timeliness.MIN_BAR_CUTOFF),
            as_of_note="分时通道只有 HH:MM，日期部分取自服务器时刻"
                       "（分时固定取当日）",
        ))

    def get_futures_bars(self, code: str, market: int | None = None,
                         count: int = 700, period: str = "day") -> Table:
        """**期货 K 线**（经典二进制协议，命令 `0x122E`），返回 `Table`。

        为什么要单独一个方法、不走 `get_bars`
        --------------------------------------
        `get_bars` 走的是 `HQServ:PBFXT` + protobuf，**对期货一律 0 行**
        （60 组码形态 × 市场号实测）。期货 K 线在**另一条协议**上：
        帧里没有命令名字符串，只有 `命令号(0x122E) + 48 字节定长体`，
        ctl 是 `0x03`、标记位 `b4 26`（protobuf 帧是 `4b 26`）—— 抄错任何一个字节
        都会被服务端直接断开。帧头字节取自 `raw/pcap/cap_1029_090838.pcap` 的真实帧。

        列
        --
        `Date / Open / High / Low / Close` 是**实测校验过**的（700 根逐根满足
        `low ≤ min(open, close) ≤ max(open, close) ≤ high`）；
        `OpenInterest / Volume / AvgPrice` 是按量级关系**推断**的（见 `_engine/hq_classic.py`）；
        `AvgPrice` 在未结算那根常为 0.0（像结算均价，但没有独立标签证据，所以只叫均价）。

        周期（2026-10-29 实测）
        ----------------------
        `period` 支持 `"1m" / "5m" / "15m" / "30m" / "day" / "week" / "month"`：
        协议上是**同一个命令、同一种 36 B 记录**，只改请求体第 26 字节的枚举值。
        **分钟周期会自动多一列 `Time`（`HH:MM`）**，因为同一 `Date` 下有多根。
        ⚠️ `60m` **故意不支持**：协议值 `3` 实测会让服务端断连（`WinError 10053`），没验证过的值不放出来。

        参数
        ----
        code : str
            合约码，如 `"MA2612"` / `"CU2612"` / `"IF2611"`（也接受 `"28:MA2612"`）。
        market : int | None
            市场号（28 郑商所 / 29 大商所 / 30 上期所·能源 / 66 广期所 / 47 中金所）。
            `None` 时从 `"市场号:代码"` 写法里取；再没有就按品种字母猜（不保证）。
        count : int
            要多少根，默认 700（= 服务端单页上限，实测）。

        注意
        ----
        * 手续费/保证金/合约乘数走 F10（`ph_qhf10_zl_v2`），不在这里
        * 夜盘那根归属**下一个交易日**（实测：10-29 夜盘拿到 `Date=20261030`），
          这是交易所口径，不是脏数据
        """
        from .._engine import hq_classic as classic
        from ..symbols import parse_quote

        if market is None:
            if ":" in str(code):
                market, code = parse_quote(code)      # 显式写法：市场号已经给了
            else:
                market = classic.market_of(code)      # 按品种字母推断；猜不出就报错
        code = str(code).upper()
        mk = int(market)
        if mk not in classic.FUTURES_MARKETS:
            raise errors.OutOfScope(
                "%s 的市场号 %s 不是期货（本方法只服务 28 郑商所 / 29 大商所 / "
                "30 上期所·能源 / 47 中金所 / 66 广期所）。A 股/港股/期权请用 get_bars"
                "（走 PBFXT）—— 两者是不同的协议，别混。" % (code, mk))
        if not any(ch.isalpha() for ch in code):
            raise errors.OutOfScope(
                "%s 不像期货合约码：期货要写成「品种字母+年月」，如 MA2612 / CU2612 / IF2611。"
                "纯数字代码请用 get_bars" % code)
        self._check_quote_symbol("%d:%s" % (mk, code))   # 发请求前先校验写法
        t0 = time.monotonic()
        cols, rows = classic.get_bars(code, mk, count=int(count), period=period)
        if not rows:
            raise errors.EmptyResult(
                "%s（市场号 %s）没取到 K 线：确认合约码带年月的写法（如 MA2612），"
                "以及市场号是否属于期货（28/29/30/47/66）" % (code, market))
        table = Table(cols=list(cols), rows=rows, cmd="HQServ.FXT(0x122E)")
        # 经典协议没有 protobuf 那套信封，但**语义层照样要盖章**：
        # as_of = 末根日期（夜盘那根归属下一交易日，这是交易所口径）
        self._stamp_table(
            table, "HQServ.FXT(0x122E)", classic.CTL,
            host=self._session_host(), t0=t0,
            status=timeliness.judge_unregistered(server_now=self._now()),
            as_of=("%s %s" % (rows[-1][0], rows[-1][1]) if rows and "Time" in cols
                   else (rows[-1][0] if rows else None)),
            status_note="经典二进制协议（0x122E）：服务端不带「现在几点」字段，"
                        "时效按未登记通道口径保守处理；夜盘那根归属下一交易日")
        return table

    def get_ticks(self, symbol: str | tuple, count: int = 200,
                  max_pages: int = 50) -> list[Tick]:
        """逐笔成交（`HQServ:PBTickEx`，2026-10-27 打通）。返回 `list[Tick]`，**按时间升序**（旧→新）。

        **翻页是自动的**：首页锚点 `"0"`（最新一页），之后每页锚点 = 上一页响应里的
        **「区间起点」**（`field1.field4` 的 `"1995,2095"` 取 `1995`）。
        ⚠️ 锚点**不是**行里的 `Second`（拿 `Second` 当锚点会回一整页 0 —— 实测踩过）。

        停止条件（任一满足）：拿到 `count` 条 / 某页 0 行 / 区间起点为 0 / 翻满 `max_pages` 页。
        按**协议行的序号**（`区间起点 + 行内下标`）去重，所以多页衔接**不会重复也不会丢**。

        **单位**：`price` 元；`vol` **手**（与 `Quote.vol`/`Bar.vol` 同单位）。
        **买卖方向：本库不提供**（`Tick.bs_flag` 恒为 `None`，**声明式不可用**）
        ------------------------------------------------------------------
        机器可读的清单在 `models.UNPROVIDED_TICK_FIELDS`（测试会对真实样本复核它
        确实恒 None；服务端哪天开始给这个字段，那条测试会红）。
        阶段 4 实证（2026-10-27，600519，1200 笔真实逐笔）：
          * `trade_count` **已删除**：`PBTickEx` 一行就是**一笔**成交，协议里根本
            没有"笔数"字段。这不是"暂不可用"，是概念不存在；旧代码填 0 是编数据。
          * `bs_flag`：服务端**没有**可直接判定买卖方向的字段，恒 `None`。
            ⚠️ 旧 docstring 曾写「`bs_flag` 恒等于 2 = 未知」，那是**错的**
              （2 会被下游读成"卖"），现在是 `None`。
          * `raw["InOutFlag"]` 有 4 个取值，实测分布与含义（**相关 ≠ 实证，故不映射**）：
            - `0`：608/1200 笔，相对上一笔涨 65.9% / 跌 13.2% → **像主动买**；
            - `1`：358/1200 笔，相对上一笔跌 76.8% / 涨 10.3% → **像主动卖**；
              0/1 方向是"高度相关但仍有 13%~34% 不一致"，**不足以当判据**，
              所以库不把它映射成 `bs_flag`（映射错 = 把整批数据的方向搞反）；
            - `5`：20/20 笔**全在 15:05–15:30、且全部成交在收盘价**（量 1–11 手）
              → 这是**盘后固定价格交易**（这一条是**实证**，按时间与价格双重合判定）；
            - `2`：全天零星 16 笔，其中 15:00:01 那笔 1382 手、成交价=收盘价
              → 至少收盘那笔是**收盘集合竞价**；其余同 flag 的盘中笔含义未定。
          * `HKTTFlag` 实测是 `InOutFlag` 的**单字节回声**（300/300 逐笔相等，
            如 `InOutFlag=1` → `HKTTFlag="\x01"`）；`HKInOutFlag` 恒 `"0"`（无信息量）。
          * **未定名字段**（`VolInStockDiff`/`InOutFlag`/`HKTTFlag`/`HKInOutFlag`）
            一律只放在 `tick.raw` 里，原样可查、本库不解释。

        参数：
            symbol: `"600519"` / `"sh600519"` / `(1, "600519")` 等，交给 `symbols.parse`
            count:  要多少笔（默认 200；每页 100，自动翻页）
            max_pages: 最多翻多少页（防死循环，默认 50）

        语义层（阶段 1）：返回 `Ticks`（`list` 子类），`provenance` 带 `as_of`
        （服务器日期 + 末笔 `HH:MM:SS`）、`status`、`fetched_at`、来源、`elapsed`。
        逐笔用 `CLOSE_CUTOFF` 判（盘后固定价格成交到 15:29 还在进来，别提前宣布定稿）。
        """
        from .._engine import hq_extra

        market, code = self._check_symbol(symbol)
        want = int(count)
        if want <= 0:
            raise ValueError("count 必须 > 0（收到 %r）" % (count,))

        def transport():
            got = _collect_ticks(
                lambda a: hq_extra.ticks(code, market, anchor=a, count=100),
                market, code, want, max_pages)
            info = self._now()
            last_time = getattr(got[-1], "time", None) if got else None
            as_of = (("%s %s" % (info.at.date().isoformat(),
                                 last_time or "")).strip()
                     if last_time else None)
            return Ticks(got), as_of

        return self._fetch(self._FetchSpec(
            cmd="HQServ:PBTickEx", ctl=0x11, shape="series",
            transport=transport, codec=lambda got: got,
            empty_msg="%s 当日无逐笔数据" % symbols.text_of(symbol),
            judge=lambda info: timeliness.judge_intraday(
                info, cutoff=timeliness.CLOSE_CUTOFF),
            as_of_note="逐笔通道只有 HH:MM:SS（当日秒数），日期部分取自服务器时刻",
        ))

    # ── 指标 / 涨跌停（本地计算，契约见 API设计.md §2.7）─────────────────

    def get_indicators(self, symbol: str | tuple,
                       indicators: Iterable[str] | None = None,
                       period: str = "day",
                       count: int = 120) -> Table:
        """由 `get_bars` 派生的技术指标，**行与 K 线一一对应**。

        ```python
        c.get_indicators("600519", count=60)                  # 默认全套
        c.get_indicators("600519", {"ma": {"n": [5, 20]}})    # 只算两条均线
        ```

        返回 `Table`：`cols = ["date","close"] + 指标列`，无值的格子是 `None`
        （不是 0 —— 0 和"周期不足"必须能区分）。口径见 `tdxdata/indicator.py`。
        """
        from .. import indicator as _ind

        bars = self.get_bars(symbol, period=period, count=count)
        cols = ["date", "close"]
        series: list[list] = []
        for col, vals in _indicator_columns(_ind, bars, indicators):
            cols.append(col)
            series.append(vals)

        rows = []
        for i, b in enumerate(bars):
            row = {"date": b.date, "close": b.close}
            for j, col in enumerate(cols[2:]):
                row[col] = series[j][i]
            rows.append(row)
        # 派生表：语义层信息**整份继承自那批 K 线**（它就是由这批 K 线算出来的，
        # 独立性零 —— 末根是不定稿的，指标也一定不是定稿的）。`period`/`count` 是
        # 派生表自己的口径凭据，与 `get_breadth` 同一套词表。
        table = Table(cols=cols, rows=rows, cmd="local:indicator")
        table.inherit_provenance(bars, **{"period": period, "count": len(bars)})
        return table

    def get_price_limits(self, symbol: str | tuple,
                         prev_close: float | None = None,
                         is_st: bool = False) -> tuple[float, float]:
        """涨跌停价 `(limit_up, limit_down)`，按板块规则 + 交易所取整。

        `prev_close` 不给就取最近一根日线收盘（= 上一交易日收盘）。
        ST 判定需要证券名称，本库不做名称推断 —— **要 5% 就显式传 `is_st=True`**，
        否则一律按非 ST 板块幅度算（这是契约，不是猜测）。
        """
        from .. import limits as _limits

        _mkt, code = self._check_symbol(symbol)
        if prev_close is None:
            bars = self.get_bars(symbol, period="day", count=10)
            prev_close = bars[-1].close
        return _limits.price_limits(prev_close, code, is_st=is_st)
