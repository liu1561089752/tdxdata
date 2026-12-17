# -*- coding: utf-8 -*-
"""扩展 PB 通道产品层实现：统一封装 `_fetch` 管道、标的范围门禁与 `as_of` 提取。

遵循 `sections/` 约定（与 `boards.py`/`flow.py` 一致）：所有入口函数首参为 `Client`，
避免反向 import `client.py` 形成循环依赖；底层取数仍直接调 `_engine.hq_pb` 公开函数，
保持 `test_meta_coverage` / `test_symbol_scope` 的 monkeypatch 桩seam 零变更。
"""
from __future__ import annotations

from typing import Callable

from .. import errors, timeliness
from .._engine import hq_pb as _pb
from ..models import Table


def _row_as_of(row: dict, *, include_time: bool = False) -> str | None:
    """从数据行提取标准 `as_of` 字符串（`YYYY-MM-DD` 或 `YYYY-MM-DD HH:MM[:SS]`）。"""
    d = row.get("date")
    if include_time:
        t = row.get("time")
        if d and t:
            return "%s %s" % (d, t)
    return d


def _fetch_pb_table(
    client,
    *,
    cmd: str,
    ctl: int,
    fetcher: Callable[[], tuple[list[str], list[dict]] | None],
    empty_msg: str,
    judge=None,
    as_of_mode: str = "none",
    as_of_note: str = "",
    extra: dict | None = None,
) -> Table:
    """所有扩展 PB 表格通道的统一取数封装。

    `as_of_mode`:
      * `"none"`    — 回包无日期，恒 `None`；
      * `"first_d"` — 取首行 `date`；
      * `"last_d"`  — 取末行 `date`；
      * `"last_dt"` — 取末行 `date + " " + time`（缺 `time` 时退回 `date`）。
    """
    def transport():
        got = fetcher()
        if not got or not got[1]:
            return ([], []), None
        cols, rows = got
        if as_of_mode == "first_d":
            as_of = _row_as_of(rows[0], include_time=False)
        elif as_of_mode == "last_d":
            as_of = _row_as_of(rows[-1], include_time=False)
        elif as_of_mode == "last_dt":
            as_of = _row_as_of(rows[-1], include_time=True)
        else:
            as_of = None
        return (cols, rows), as_of

    return client._fetch(client._FetchSpec(
        cmd=cmd,
        ctl=ctl,
        transport=transport,
        codec=lambda got: (got[0][0], got[0][1]),
        empty_msg=empty_msg,
        judge=judge,
        as_of=None if as_of_mode == "none" else (lambda got: got[1]),
        as_of_note=as_of_note,
        extra=extra,
    ))


def _close_cutoff_judge(info):
    return timeliness.judge_intraday(info, cutoff=timeliness.CLOSE_CUTOFF)


def get_price_distribution(client, symbol: str | tuple, *, date: int = 0) -> Table:
    """分价表（`HQServ.PBFJB`）。"""
    market, code = client._check_symbol(symbol)
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBFJB",
        ctl=_pb.FJB_CTL,
        fetcher=lambda: _pb.price_distribution(code, market=market, date=date),
        empty_msg="PBFJB 未返回分价数据（%s, date=%s）" % (code, date),
        judge=_close_cutoff_judge,
        as_of_mode="none",
        as_of_note="PBFJB 分价表回包不含时间戳字段，as_of 无法确定",
        extra={"code": code, "market": market, "date": date},
    )


def get_gbbq(client, symbol: str | tuple) -> Table:
    """股本变迁 / 真实除权除息（`HQServ.PBGbbq`）。"""
    market, code = client._check_symbol(symbol)
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBGbbq",
        ctl=_pb.GBBQ_CTL,
        fetcher=lambda: _pb.gbbq(code, market=market),
        empty_msg="PBGbbq 未返回除权除息数据（%s）" % code,
        as_of_mode="last_d",
        as_of_note="无除权记录日期时 as_of 为 None",
        extra={"code": code, "market": market},
    )


def get_auction(client, symbol: str | tuple, *, count: int = 200,
                include_close: bool = True) -> Table:
    """集合竞价逐秒试撮序列（`HQServ.PBAuction`）。"""
    market, code = client._check_symbol(symbol)
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBAuction",
        ctl=_pb.AUCTION_CTL,
        fetcher=lambda: _pb.auction(
            code, market=market, count=count, include_close=include_close),
        empty_msg="PBAuction 未返回集合竞价数据（%s）" % code,
        judge=_close_cutoff_judge,
        as_of_mode="none",
        as_of_note="PBAuction 只有当日秒数（无日期字段），as_of 无法确定",
        extra={"code": code, "market": market, "count": count},
    )


def get_ipo_calendar(client, kind: int = 0) -> Table:
    """新股申购日历（`HQServ.PBXgsg`）。"""
    if kind not in (0, 1):
        raise errors.ParamError("kind 只支持 0（A股）或 1（港股），收到 %r" % (kind,))
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBXgsg",
        ctl=_pb.XGSG_CTL,
        fetcher=lambda: _pb.ipo_calendar(kind=kind),
        empty_msg="PBXgsg 未返回新股申购数据（kind=%s）" % kind,
        as_of_mode="none",
        as_of_note="PBXgsg 按申购日/上市日列于行内，无单一表格 as_of",
        extra={"kind": kind},
    )


def get_stock_capital_flow(client, symbol: str | tuple, *,
                           only_today: bool = False,
                           count: int = 30) -> Table:
    """单只个股历史/当日资金流向（`HQServ.PBONEZJLX`）。"""
    market, code = client._check_symbol(symbol)
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBONEZJLX",
        ctl=_pb.ONEZJLX_CTL,
        fetcher=lambda: _pb.stock_capital_flow(
            code, market=market, only_today=only_today, count=count),
        empty_msg="PBONEZJLX 未返回资金流数据（%s）" % code,
        as_of_mode="first_d",
        as_of_note="PBONEZJLX 无日期行时 as_of 为 None",
        extra={"code": code, "market": market, "only_today": only_today},
    )


def get_order_book(client, symbol: str | tuple) -> Table:
    """五档买卖盘与个股详细盘口（`HQServ.PBHQInfo`）。"""
    market, code = client._check_symbol(symbol)
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBHQInfo",
        ctl=_pb.HQINFO_FULL_CTL,
        fetcher=lambda: _pb.order_book(code, market=market),
        empty_msg="PBHQInfo 未返回盘口数据（%s）" % code,
        judge=_close_cutoff_judge,
        as_of_mode="last_dt",
        as_of_note="PBHQInfo 无日期字段时 as_of 为 None",
        extra={"code": code, "market": market},
    )


def get_history_ticks(client, symbol: str | tuple, *, date: int = 0,
                      count: int = 200, max_pages: int = 20) -> Table:
    """历史/当日逐笔成交（`HQServ.PBEXTick`）。"""
    market, code = client._check_symbol(symbol)
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBEXTick",
        ctl=_pb.EXTICK_CTL,
        fetcher=lambda: _pb.ext_ticks(
            code, market=market, date=date, count=count, max_pages=max_pages),
        empty_msg="PBEXTick 未返回逐笔数据（%s, date=%s）" % (code, date),
        as_of_mode="last_dt",
        as_of_note="PBEXTick 无日期行时 as_of 为 None",
        extra={"code": code, "market": market, "date": date, "count": count},
    )


def get_intraday_dde(client, symbol: str | tuple, *, kind: int = 0) -> Table:
    """个股分时 DDE 累计成交额与分档统计（`HQServ.PBZSTDDE`）。"""
    market, code = client._check_symbol(symbol)
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBZSTDDE",
        ctl=_pb.ZSTDDE_CTL,
        fetcher=lambda: _pb.intraday_dde(code, market=market, kind=kind),
        empty_msg="PBZSTDDE 未返回分时 DDE 数据（%s）" % code,
        judge=_close_cutoff_judge,
        as_of_mode="none",
        as_of_note="PBZSTDDE 回包不含日期时间字段，as_of 无法确定",
        extra={"code": code, "market": market, "kind": kind},
    )


def get_stock_tips(client, symbol: str | tuple) -> Table:
    """个股重要提示/分红除权预告（`HQServ.PBTipinfo`）。"""
    market, code = client._check_symbol(symbol)
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBTipinfo",
        ctl=_pb.TIPINFO_CTL,
        fetcher=lambda: _pb.stock_tips(code, market=market),
        empty_msg="PBTipinfo 未返回个股提示（%s）" % code,
        as_of_mode="none",
        as_of_note="PBTipinfo 提示文本按条展示，无统一表级 as_of",
        extra={"code": code, "market": market},
    )


def get_intraday_signals(client, *, kind: int = 0, last_hms: int = 0) -> Table:
    """盘中异动与板块信号流（`HQServ.PBPzxh`）。"""
    return _fetch_pb_table(
        client,
        cmd="HQServ.PBPzxh",
        ctl=_pb.PZXH_CTL,
        fetcher=lambda: _pb.intraday_signals(kind=kind, last_hms=last_hms),
        empty_msg="PBPzxh 未返回盘中异动信号（kind=%s）" % kind,
        judge=_close_cutoff_judge,
        as_of_mode="last_dt",
        as_of_note="PBPzxh 无日期行时 as_of 为 None",
        extra={"kind": kind, "last_hms": last_hms},
    )
