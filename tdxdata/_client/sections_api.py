# -*- coding: utf-8 -*-
"""语义层（`sections/*`）的入口方法 —— `_SectionsMixin`（v0.4 T20）。

每个方法只做"取数 → 交给 `sections/*` 解码 → 盖 Provenance"，**列语义都在
`tdxdata/sections/`**，这里不重复造字段名。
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


class _SectionsMixin:
    """mixin: _SectionsMixin"""

    # ── 财务 / F10 / 分红（B 组，契约见 API设计.md §2.7）──────────────────

    def get_finance(self, symbol: str | tuple, kind: str = "zcfz") -> Table:
        """财务报表（资产负债表 / 利润表 / 现金流量表 / 主要指标…）。

        标准字段名见 `tdxdata/sections/mapping.py`，原始列在每行 `raw` 里。
        `kind` 不认识会抛 `ValueError` 并列出全部合法取值。
        """
        from ..sections import finance as _finance

        self._check_symbol(symbol)          # 位数/期货/两义：进网络之前就拦
        return _finance.get_finance(self, symbol, kind=kind)

    def get_f10(self, symbol: str | tuple, section: str = "gsjj") -> Table:
        """F10 个股资料（公司简介 / 经营分析 / 股东 / 分红…）。"""
        from ..sections import f10 as _f10

        self._check_symbol(symbol)          # 位数/期货/两义：进网络之前就拦
        return _f10.get_f10(self, symbol, section=section)

    def get_xdxr(self, symbol: str | tuple) -> Table:
        """分红融资（`ph_agf10_fhrz`）。手机版 7615 无独立除权除息命令。"""
        from ..sections import xdxr as _xdxr

        self._check_symbol(symbol)          # 位数/期货/两义：进网络之前就拦
        return _xdxr.get_xdxr(self, symbol)

    # ── 板块 / 资金 / 市场（C 组）────────────────────────────────────────

    def get_boards(self, kind: str = "all") -> Table:
        """板块列表。`kind`：all / industry / concept / area / index。"""
        from ..sections import boards as _boards

        return _boards.get_boards(self, kind=kind)

    def board_page(self, offset: int = 0, page_size: int = 44,
                   market: int = 10004) -> tuple[list, list]:
        """板块清单分页行情（`PBMultiHQ` 的板块域）。

        `market`：10008 一级行业 / 10001 二级 / 10002 三级 / 10004 概念（默认）
        / 10005 风格 / 10006 地区。返回 `(列名, 行)`，行里带
        `Code`/`Setcode`/`Name`/`CLOSE`/`NOW`/`AMOUNT`。
        手机端「板块」页就是按 `offset` 步进 44 这么翻的（2026-10-26 抓包实测）。

        语义层（阶段 1）：返回值仍是 **`(cols, rows)` 二元组**（签名不变），
        但 `rows` 换成 `Quotes`（`list` 子类），`provenance` 里带 `status` / `fetched_at` /
        来源 / `elapsed`；`as_of` 记 `None`（这条通道无时间列）。
        """
        from .._engine import hq_pb

        cols = ["Code", "Setcode", "Name", "CLOSE", "NOW", "AMOUNT"]

        def transport():
            _c, rows = hq_pb.get_market_page(
                market=market, offset=offset, page_size=page_size, cols=cols)
            return Quotes(rows or [])

        box = self._fetch(self._FetchSpec(
            cmd="HQServ.PBMultiHQ", ctl=0x12, shape="series",
            transport=transport,
            # ⚠️ 空**不是**错误：`_fetch_multihq_boards` 靠"某页 0 行"判翻页到底
            # （`empty < 2` 计数器）。这里的旧语义从不为空抛异常。
            empty_msg=None,
            judge=lambda info: timeliness.judge_intraday(
                info, cutoff=timeliness.CLOSE_CUTOFF),
            as_of=None,
            as_of_note="板块行情（PBMultiHQ）回包无时间列，as_of 无法确定",
        ))
        return cols, box

    def get_board_members(self, board: str | tuple) -> Table:
        """板块成分股。`board` 可给板块名或板块代码。"""
        from ..sections import boards as _boards

        return _boards.get_board_members(self, board)

    def get_capital_flow(self, symbols: Iterable[str | tuple] | str | tuple | None = None) -> Table:
        """资金流向。`symbols=None` 取全市场排行，也可给单代码或代码列表。"""
        from ..sections import flow as _flow

        return _flow.get_capital_flow(self, symbols)

    def get_market_breadth(self, view: str = "summary") -> Table:
        """**实时涨跌家数**（`HQServ.PBSdstat`，ctl `0x11`）—— 全市场口径的当下截面。

        ```python
        t = c.get_market_breadth()                    # view="summary"（默认）
        t.cols
        # ['up_count', 'down_count', 'flat_count', 'limit_up_count', 'limit_down_count']
        r = t.rows[0]
        r["up_count"], r["down_count"], r["flat_count"], r["limit_up_count"]
        # 1637, 3775, 160, 35        （2026-10-23 13:18 抓包实测）
        ```

        与库内另外两条"家数"接口的区别（**三者不可互相替代**）
        --------------------------------------------------
        | 方法 | 通道 | 内容 | 频率 |
        |---|---|---|---|
        | **本方法** | `HQServ.PBSdstat` | **此刻的**涨/跌/平/涨停/跌停家数 | **实时快照**（一次一帧） |
        | `get_market_stat("updown")` | `CWServ.ph_datacenter_zdt_zdfx` | **最近 30 个交易日的涨停/跌停家数** | 历史序列（按日） |
        | `get_breadth("880005")` | `HQServ.PBFXT` | `880005` 的**日 K 线**四价即四个家数 | 历史序列（按日） |

        一句话：**要"现在多少家在涨"用本方法；要"涨跌家数的历史曲线"用那两条。**
        `PBSdstat` 的请求里连代码位都没有（只有视图码），所以它天生是全市场口径，
        不能按代码取；`PBZST(880005)` 才是"带时刻轴的家数序列"。

        `view` 两档（`field2` 视图码）
        ---------------------------
        * `"summary"`（默认，`field2=4`）→ **1 行**，5 个标准列。语义已定：
          `up_count/down_count/flat_count` = `field1/2/3`，
          `limit_up_count/limit_down_count` = `field4/5`。
          定标依据（三命令同刻互证）：`up+down+flat ≡ 5572`（27 帧无一例外，5572 =
          当日有价证券总数），且同一分钟里 `PBHQInfo` 的 `f8/f5/f7/f28/f29` 与
          `PBZST(880005)` 的 `Now/Average` 给出**同一组数**（1637/3775/160/35/15）。
        * `"minute"`（`field2=3`）→ **N 行**逐分钟序列，列 `minute_index` + `f2`。
          `minute_index` 是**行序（0 基）**，实测每行 = 当日走过的一分钟
          （行数 121@11:30 / 139@13:18 / 242@15:00，午休不占行），所以可当时刻轴用；
          本库**不**把它换算成 `HH:MM`（跳空/半日市的换算没有证据）。
          ⚠️ `f2`（服务端每行一个 float32 标量）与每行那 10 个 `uint32` 的
          **语义未定**：`f2` 照协议字段名保留，10 个整数**不进标准列**、原样放
          `row["raw"]["u32"]`。已排除的解释记在 M6 报告 §1.3（不是六大主指数、
          不是家数、不是累计成交额）。**别把 `f2` 当点位或家数用。**

        ⚠️ `provenance.as_of` 恒 `None`：`PBSdstat` 回包里**没有任何日期/时间字段**
        （只有 `field2`=条数和记录体），所以拿不到数据时刻 —— 这不是"忘了填"，
        是通道不给。要日期请配 `get_quotes(["999999"])` 的 `HqDate`。
        ⚠️ 缺字段 → 该列是 `None`（**不是 0**）。protobuf 里"没发"与"发了 0"在线上
        等价，本库无法区分，所以按"不知道"处理（红线：unknown ≠ 0）。
        ⚠️ 无数据 → `raise errors.EmptyResult`。
        """
        from .._engine import hq_pb as _pb

        v = str(view or "").strip().lower()
        if v not in ("summary", "minute"):
            raise ValueError("view 只支持 'summary' / 'minute'（收到 %r）；"
                             "'all' 没有通道 —— 两个视图的列结构互斥，拼一张表只能造列名"
                             % (view,))

        def transport():
            got = _pb.market_breadth(v)
            if not got:
                raise errors.EmptyResult(
                    "PBSdstat 没回包（view=%s）。该命令的请求只有视图码，"
                    "回包为空通常意味着服务端当前不给这条统计" % v)
            if got["shape"] == "summary":
                fields = got.get("fields") or {}
                if not fields:
                    raise errors.EmptyResult(
                        "PBSdstat(view=%s) 回包里没有家数字段"
                        "（脚本判为 summary 形状但字段全空）" % v)
                cols = ["up_count", "down_count", "flat_count",
                        "limit_up_count", "limit_down_count"]
                row = {}
                for fno, name in zip((1, 2, 3, 4, 5), cols):
                    row[name] = fields.get(fno)         # 缺就是 None，不补 0
                note = ("实时涨跌家数（全市场口径，请求里没有代码位）。"
                        "与 get_market_stat('updown') 的区别：后者是最近 30 个交易日的"
                        "涨跌停历史；与 get_breadth('880005') 的区别：后者是日 K 线序列。"
                        "本方法只给'此刻'的截面，没有时刻字段 → as_of=None")
                return (cols, [row]), note, {"view": v, "off": got.get("off")}
            rows_raw = got.get("rows") or []
            if not rows_raw:
                raise errors.EmptyResult(
                    "PBSdstat(view=%s) 回了 0 行逐分钟数据" % v)
            cols = ["minute_index", "f2"]
            rows_ = []
            for i, r in enumerate(rows_raw):
                rows_.append({
                    "minute_index": i,              # 行序 = 当日走过的第 i 分钟
                    "f2": r.get("f2"),              # 语义未定，照协议字段名
                    "raw": {"u32": r.get("u32")},   # 未定的 10 个 uint32：只进 raw
                })
            note = ("逐分钟序列：minute_index 是行序（实测 1 行 = 1 分钟，午休不占行），"
                    "未换算 HH:MM。f2 与 raw.u32 的语义未定（已排除：六大主指数点位、"
                    "涨跌家数、累计成交额），别当点位/家数用")
            return (cols, rows_), note, {"view": v}

        def codec(got):
            cols_rows, note, extra = got
            return {"cols": cols_rows[0], "rows": cols_rows[1],
                    "notes": note, "extra": extra}

        return self._fetch(self._FetchSpec(
            cmd="HQServ.PBSdstat", ctl=0x11,
            transport=transport, codec=codec,
            as_of=None,
            as_of_note="PBSdstat 回包不含日期/时间字段（只有条数+记录体），as_of 无法确定",
        ))

    def get_market_stat(self, kind: str = "updown") -> Table:
        """市场概览。`kind`：updown（涨跌停家数）/ industry（行业涨跌）/ sentiment（情绪）。

        `kind="all"` **合法但会抛 `NotSupportedError`**：这三类的列结构互斥
        （按日 ×2 计数 / 按行业 ×2 计数 / 单行多指标），拼成一张表只能是造列名。
        """
        from ..sections import flow as _flow

        return _flow.get_market_stat(self, kind=kind)

    def get_price_distribution(self, symbol: str | tuple, *,
                               date: int = 0) -> Table:
        """**分价表**（`HQServ.PBFJB`，ctl `0x0E`）：按价格档位汇总成交量/主动买/主动卖。

        `price` 单位为元（协议原值÷1000），`vol`/`buy_vol`/`sell_vol` 单位为手。
        """
        from ..sections import pb_channels as _pbc

        return _pbc.get_price_distribution(self, symbol, date=date)

    def get_gbbq(self, symbol: str | tuple) -> Table:
        """**股本变迁 / 真实除权除息**（`HQServ.PBGbbq`，ctl `0x0F`）。

        相比 `get_xdxr()`（仅分红融资累计统计），本方法返回逐次除权除息（`category=1`：
        每10股派现/送转/配股）与股本变动（`category!=1`：前后流通/总股本，万股）历史记录。
        """
        from ..sections import pb_channels as _pbc

        return _pbc.get_gbbq(self, symbol)

    def get_auction(self, symbol: str | tuple, *, count: int = 200,
                    include_close: bool = True) -> Table:
        """**集合竞价逐秒试撮序列**（`HQServ.PBAuction`，ctl `0x12`）。

        返回 `time`（`HH:MM:SS`）、`second`、`price`（元）、`vol`、`leave_qty`。
        """
        from ..sections import pb_channels as _pbc

        return _pbc.get_auction(self, symbol, count=count, include_close=include_close)

    def get_ipo_calendar(self, kind: int = 0) -> Table:
        """**新股申购日历**（`HQServ.PBXgsg`，ctl `0x0F`）：`kind=0` A 股、`1` 港股。"""
        from ..sections import pb_channels as _pbc

        return _pbc.get_ipo_calendar(self, kind=kind)

    def get_stock_capital_flow(self, symbol: str | tuple, *,
                               only_today: bool = False,
                               count: int = 30) -> Table:
        """**单只个股历史/当日资金流向**（`HQServ.PBONEZJLX`，ctl `0x12`）。

        返回逐日 `date`、`vol_sum`（手）、`amount_sum`（元）、`trade_count`（成交笔数），
        原始分档数组（`Vol`/`Amo`/`VolNum`）原样保留在 `row["raw"]`。
        """
        from ..sections import pb_channels as _pbc

        return _pbc.get_stock_capital_flow(
            self, symbol, only_today=only_today, count=count)

    def get_order_book(self, symbol: str | tuple) -> Table:
        """**五档买卖盘与个股详细盘口**（`HQServ.PBHQInfo`，ctl `0x11`）。

        返回单行 `Table`，包含买一~买五（`bid1`..`bid5` / `bid1_vol`..`bid5_vol`）、
        卖一~卖五（`ask1`..`ask5` / `ask1_vol`..`ask5_vol`）、内外盘、成交笔数、
        量比、换手率、均价、涨跌停价、总市值、动态/TTM 市盈率与总/流通股本；
        完整 `CwInfo` / `StatInfo` 等原样保留在 `row["raw"]`。
        """
        from ..sections import pb_channels as _pbc

        return _pbc.get_order_book(self, symbol)

    def get_history_ticks(self, symbol: str | tuple, *, date: int = 0,
                          count: int = 200, max_pages: int = 20) -> Table:
        """**历史 / 当日逐笔成交**（`HQServ.PBEXTick`，ctl `0x11`）。

        支持传入 `date=YYYYMMDD`（默认 `0` 为最近交易日）按日期回溯逐笔明细，
        自动向前翻页去重并按时间升序排列（`date`/`time`/`second`/`price`/`vol`，
        未锚定扩展字段留在 `row["raw"]`）。
        """
        from ..sections import pb_channels as _pbc

        return _pbc.get_history_ticks(
            self, symbol, date=date, count=count, max_pages=max_pages)

    def get_intraday_dde(self, symbol: str | tuple, *, kind: int = 0) -> Table:
        """**个股分时 DDE 累计成交额与分档统计**（`HQServ.PBZSTDDE`，ctl `0x11`）。

        返回逐分钟 `minute_index`、`code` 与 `value`（累计成交额，元），
        4 组未定分档数组（`Rate`）原样保留在 `row["raw"]["rates"]`。
        """
        from ..sections import pb_channels as _pbc

        return _pbc.get_intraday_dde(self, symbol, kind=kind)

    def get_stock_tips(self, symbol: str | tuple) -> Table:
        """**个股重要提示 / 分红除权预告**（`HQServ.PBTipinfo`，ctl `0x12`）。"""
        from ..sections import pb_channels as _pbc

        return _pbc.get_stock_tips(self, symbol)

    def get_intraday_signals(self, *, kind: int = 0, last_hms: int = 0) -> Table:
        """**盘中异动与板块信号流**（`HQServ.PBPzxh`，ctl `0x0F`）。

        返回触发 `date`、`time`、`signal_type`、`signal_desc`、`sector`、`value`、
        首只关联标的 `code1`/`name1`/`market1`（完整多关联标的留在 `row["raw"]`）。
        """
        from ..sections import pb_channels as _pbc

        return _pbc.get_intraday_signals(self, kind=kind, last_hms=last_hms)
