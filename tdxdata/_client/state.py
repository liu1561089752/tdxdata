# -*- coding: utf-8 -*-
"""会话、时钟、记账 —— `_StateMixin`（v0.4 T18）。

懒建连 / 换机 / 时钟探针 / 上一交易日 / 调用记账（`last_call`）/ Provenance 组装 /
代码校验。这些方法只读写 `self` 上的状态（`_products` / `_clock` / `_cal` / …），
状态本身在 `Client.__init__` 里初始化（裸对象 `Client.__new__` 用法照旧）。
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


class _StateMixin:
    """mixin: _StateMixin"""

    # ── 产品表 ────────────────────────────────────────────────────────────

    def _check_symbol(self, symbol):
        """**所有收 `symbol` 的公开方法都必须过这里**，再往下交给 `symbols.parse`。

        为什么不放在 `symbols.parse` 里：`parse()` 是**纯函数**（给定输入给输出，
        无 warning、无"这一次要严格"的全局状态），这是它能在别处被安全复用的前提。
        "要不要提醒、要不要炸"是**调用方策略**，属于 Client。

        做两件事：
        1. 走 `symbols.parse`（位数不对 → `OutOfScope`；期货形态 → `OutOfScope`；
           垃圾输入 → `ValueError`）；
        2. **只在市场是猜出来的**时候，对两义代码提醒（`000300` 常被当成沪深300，
           实际那只在沪市）。显式写了 `sh000300` 就不再提醒 —— 否则指路文案自相矛盾。
        """
        market, code = symbols.parse(symbol)
        if code in symbols.AMBIGUOUS and not symbols.is_explicit(symbol):
            msg = ("%s 是**两义代码**：%s（本次按 %r 解析 market=%d）"
                   % (code, symbols.AMBIGUOUS[code], symbol, market))
            if getattr(self, "_strict_symbols", False):
                raise errors.AmbiguousSymbol(
                    msg + " —— 你开了 strict_symbols=True，两义代码一律拒绝；"
                          "确认口径后请显式写前缀（如 \"sh%s\"）。" % code)
            warnings.warn(msg, stacklevel=3)
        return market, code

    def _check_quote_symbol(self, symbol):
        """**报价专用**的代码校验：A 股走老路，其它资产交给 `symbols.parse_quote`。

        为什么不能直接用 `_check_symbol`：它只认 `symbols.parse()`（6 位 A 股），
        而 `get_quotes` 现在要收 `hk00700` / `31:00700` / `usNVDA` / `fxUSDCNH` /
        `28:MA2701` / `8:10012637` 这些写法 —— 用旧门禁会在**发请求之前**就炸，
        台账里"get_quotes 取港股/期权"的用法等于假的。

        为什么要**先试 A 股那条**：两义代码（`000300`）的提醒、以及"位数不对"的
        提示文案都长在那里，直接跳过去等于把老用户的提醒弄丢。

        ⚠️ 只有 `get_quotes` 用这个方法；`get_bars` / `get_ticks` 这些仍然过
        `_check_symbol`，期货/港股码照样在入口被拒（那几条通道确实没有）。
        """
        try:
            return self._check_symbol(symbol)
        except (ValueError, errors.OutOfScope):
            # 交给 parse_quote：港股 5 位、期货带年月、`市场号:代码`、us/fx 前缀都在它的射程内。
            # 它也不认就原样抛 —— 它的错误文案带着"已登记的市场号表"，比"要 6 位数字"有用得多。
            return symbols.parse_quote(symbol)

    def _ensure(self):
        """懒建连（长连接复用；断了换服务器重连）。

        **必须加锁**：多线程同时首次调用时，不加锁会各自建一条连接，
        实测 3 线程建出 4 条（多余连接泄漏且各自被服务端计入频率）。

        阶段 5：在 lane 上时返回**这条 lane 自己的** `Session`（钉死主机），
        不复用实例那条 —— 否则多 lane 会抢同一根 socket，等于还是串行。
        """
        if self._sess is not None and self._sess.alive:
            return self._sess
        with self._ensure_lock:
            if self._sess is None or not self._sess.alive:
                self._sess = self._session_mod.Session(
                    self._host, self._timeout).connect()
            return self._sess

    def _live_session(self):
        """本实例当前那条 `Session`（可能为 `None`：还没建连或刚被丢弃）。"""
        return self._sess

    def _drop_session(self) -> None:
        """丢弃本实例那条 `Session`（断连且重连也失败时用）。

        只把引用置 `None`，**不在这里 close**（重连/换机内部已经 `_kill()` 过 socket）。
        """
        self._sess = None

    # ── 批处理（**恒为串行**）───────────────────────────────────────────

    def _map_independent(self, fn, items, *, what: str = ""):
        """把一批**彼此独立**的取数跑完，结果**按 `items` 原序**返回。

        ⚠️ **这是纯串行**（`[fn(x) for x in items]`）。名字里的 "map" 是为了
        保留调用方（`sections/flow.py`）的既有接缝，**不代表并发** ——
        2026-10 起本库不再提供任何形式的并发取数，原因见模块 docstring
        的实测表（按来源 IP 配额，多开连接换不来多份配额，还会永久死锁）。

        用它的前提仍然成立（且现在只有第一个是必需的）：
        1. 这些调用**彼此独立**（互不依赖对方的返回值）；
        2. 拼装结果时**顺序有意义**，所以按输入原序返回；
        3. `fn` 抛什么，这里就按**原类型**往外抛第一个。
        """
        # ⚠️ **遇错即停**（与改造前串行路径逐字节一致）：不吞异常、不继续烧配额。
        # `fn` 抛什么就按原类型往外抛（`EmptyResult` 之类由 `fn` 自己先接住）。
        return [fn(x) for x in list(items)]

    # ── 语义层：时刻 / 时效 / 来源（阶段 1）───────────────────────────────
    #

    # 这一组方法只做两件事：**给每次取数标上"什么时候的、是不是最终值"**，

    # 以及**记住这次请求打到哪儿、花了多久**。它们**绝不改变任何取值语义**

    # （不改返回的数据、不改重试/退避、不加 socket 行为），且**自身永不抛错**：

    # 取不到时刻就降级成本机时钟并标注，绝不让"元信息不可得"拖垮一次取数。

    def _clock_obj(self):
        """取（或懒建）本实例的时钟。

        · 外部注入（`self._clock = FakeClock(...)`）→ 直接用；
        · 否则建 `HybridClock`（**双源交叉校验**：服务器日期 + 本机时分 + 指数收盘标记），
          探针 = 一条便宜的行情查询；
        · 未初始化（`Client.__new__` 造出来的测试裸对象）→ 建**无探针**的
          时钟，直接走本机时钟并标注 —— 这种对象绝不能因为补 meta 去联网。
        """
        clk = getattr(self, "_clock", None)
        if clk is not None:
            return clk
        if not getattr(self, "_probe_allowed", False):
            clk = timeliness.HybridClock(
                None, note="不允许探针（用户关了 clock_probe，或 Client 没跑 __init__）")
        else:
            clk = timeliness.HybridClock(self._probe_quote_time)
        self._clock = clk
        return clk

    def _local_clock_note(self) -> str:
        """本机时钟兜底时写进 `Provenance.notes` 的**稳定**取值。

        两个值刻意区分开（都是有限枚举，不随过程变，否则黄金门禁会抖）：
          · `"local-clock-disabled-by-user"` —— 用户传了 `clock_probe=False`；
          · `"local-clock-fallback"` —— 想探针但没拿到服务器时刻。
        两者原因完全不同，混成一个会让"用户主动关掉"看起来像"探针坏了"。
        """
        return ("local-clock-disabled-by-user"
                if not getattr(self, "_clock_probe", True)
                else "local-clock-fallback")

    def _snapshot_status(self):
        """「**快照类**通道」的时效判定（报价/块数据/抽样/板块统计都用它）。

        这些通道回的都是"服务端此刻的截面"，没有数据日期、也没有分页时刻，
        所以只能按 CLOSE_CUTOFF 判 `FINAL` / `PROVISIONAL`，`as_of` 一律 `None`
        + `as_of_note` 说明为什么（阶段 1.5 的契约：`as_of is None` 必须配 note）。
        """
        return timeliness.judge_intraday(self._now(),
                                         cutoff=timeliness.CLOSE_CUTOFF)

    def _now(self) -> NowInfo:
        """服务器当前时刻（带锚点缓存）。**永不抛错。**

        返回值里的 `clock` 标明这次是服务端时刻（`"server"`）还是本机兜底
        （`"local"`）—— 后者一定带 `note`，下游能看出"这个时刻不可全信"。
        """
        try:
            info = self._clock_obj().now()
        except (KeyboardInterrupt, SystemExit, GeneratorExit):
            raise
        except BaseException as exc:                        # noqa: BLE001
            return NowInfo(datetime.now(), "local",
                           "local-clock-fallback: clock.now() 抛 %s" % type(exc).__name__)
        if not isinstance(info, NowInfo):                    # 注入的时钟不合协议
            return NowInfo(datetime.now(), "local",
                           "local-clock-fallback: 注入的时钟没按 Clock 协议返回 NowInfo")
        return info

    def _probe_quote_time(self):
        """一条**便宜的**行情查询取 `(服务器交易日, 最后成交时刻)`（指数 999999）。

        为什么是 `PBCombHQ`：它是唯一**回包里带服务端日期/时间**的通道
        （`Quote.server_time` 就是从这两列来的），一次 1 个代码的请求最省。
        拿不到就返回 `None`，由 `HybridClock` 退回本机时钟并标注。

        ⚠️ 这里**不复用** `self.get_quotes()`：那个方法自己也要补 meta，
        走它会绕回本方法造成递归。所以直接用 `_engine` 层。

        ⚠️ 返回的是**两个事实**，不是一个时刻：`HqDate` 是可信的"今天哪一天"，
        而 `HqTime` 是"最后成交时刻"（收盘后冻结，不能当"现在几点"）。
        怎么用见 `timeliness.HybridClock` 的类文档。
        """
        from .._engine import hq_extra as _x

        cols, rows = _x.get_quotes(["999999"], batch=1)
        if not rows:
            return None
        raw = dict(zip(cols, rows[0]))
        d = timeliness.parse_yyyymmdd(raw.get("HqDate"))
        t = timeliness.parse_hhmmss(raw.get("HqTime"))
        if d is None or t is None:
            return None
        return (d, t)

    def _prev_trade_date(self):
        """**上一交易日**（`datetime.date`）；取不到 `None`。

        PROD-002 收编：事实源收口到 `self.calendar.prev(today)`（单一事实源，
        判据见 `tdxdata/calendar.py` 的模块文档）。这里保留两件事：
          · **按服务器日缓存**（同一天只算一次）—— 日历实例另有 (方向, 锚点)
            级缓存，这层是"今天别重复算"的粗粒度闸；
          · **递归重入保护**（`_in_cal`）：`calendar.prev` 内部若再走回
            `_prev_trade_date`（理论不该发生），直接给 `None` 别绕圈。

        ⚠️ `clock_probe=False`（或裸 Client）时**一次都不去取** —— 硬约束不变：
        用户关掉探针就等于"一个多余请求都不许发"，日历同关。
        取不到就 `None`，判定端会降级成 `PROVISIONAL`/`DELAYED`
        （**绝不当成 FINAL**）。
        """
        cal = getattr(self, "_cal", None)
        if cal is None:
            cal = self._cal = {}
        info = self._now()
        key = info.at.date().isoformat()
        if cal.get("key") == key:
            return cal.get("prev")
        self._cal = cal = {"key": key, "prev": None}
        if getattr(self, "_in_cal", False):          # 递归重入：直接给 None，别绕圈
            return None
        if not getattr(self, "_probe_allowed", False):
            return None                              # 关掉探针 / 裸对象：零网络
        self._in_cal = True
        try:
            # 裸 Client（没跑 __init__）没有 .calendar —— 懒挂一个
            # （它的 _probe_allowed=False → 日历同样零请求，硬约束一致）。
            cal_obj = getattr(self, "calendar", None)
            if cal_obj is None:
                cal_obj = self.calendar = TradeCalendar(self)
            cal["prev"] = cal_obj.prev(info.at.date())
        finally:
            self._in_cal = False
        return cal["prev"]

    def _session_host(self):
        """长连接那台服务器的主机名（取不到 `None`，**不编**）。

        `Provenance.host` 要能回答"这个数是从哪台服务器拿的"；
        没有活连接时返回 `None`（**绝不编一个**）。
        """
        sess = getattr(self, "_sess", None)
        return getattr(sess, "host", None) if sess is not None else None

    def _pb_host(self):
        """PB 持久连接当前落在哪台主机（取不到 `None`，**不编**）。

        `PB*` 通路是模块级持久连接（不走 `Session`），主机名记在
        `datacenter._CONN["host"]` 里 —— 这里只**读**，不改任何连接行为。
        `_engine/session.py` 的 `HOSTS` 是 **4 台**，不是 11 台。
        """
        dc = getattr(self, "_dc_mod", None)
        if dc is None:
            return None
        try:
            return dc._CONN.get("host")
        except Exception:                                    # noqa: BLE001
            return None

    def _record_call(self, cmd: str, ctl, *, host, t0: float | None,
                     cached: bool = False) -> dict:
        """记下这次调用的来源/耗时/时刻（同时刷新 `self._last_call`）。

        ⚠️ 降级标注 `clock_note` **只取有限几个稳定取值**（细节另存
        `clock_detail`，只进 `Client.last_call`）：
          · `"local-clock-fallback"` —— 想探针但没拿到服务器时刻；
          · `"local-clock-disabled-by-user"` —— 用户传了 `clock_probe=False`。
        两者原因完全不同，混成一个会让"用户主动关掉"看起来像"探针坏了"。
        """
        info = self._now()
        rec = {
            "source": (host, cmd, ctl),
            "elapsed": (round(max(0.0, time.monotonic() - t0), 4)
                        if t0 is not None else None),
            "fetched_at": info.at,
            "fetch_clock": info.clock,
            "cached": bool(cached),
        }
        if info.clock != "server" and info.clock not in timeliness.TRUSTED_CLOCKS:
            rec["clock_note"] = self._local_clock_note()   # 稳定取值，不随过程变
        if info.note:
            rec["clock_detail"] = info.note                 # 细节：仅排查用
        if info.market_closed is False:
            # 「时间说收盘了、行情说没到」→ 这条必须让人看见（它是判定被压低的**原因**），
            # 所以单独记一笔，由 `_stamp_table` / `_finish_series` 并进 notes。
            rec["status_conflict"] = info.note or "时钟与行情自相矛盾，按保守处理"
        self._last_call = rec
        return rec

    @property
    def last_call(self) -> dict:
        """最近一次取数的 `{source, elapsed, fetched_at, fetch_clock, cached}`。

        这是**排查用**的完整记录（`fetched_at` 是 aware datetime）；
        容器/表的对外出处是 `Provenance`（`provenance.to_dict()` 给 ISO 文本）。
        """
        out = dict(getattr(self, "_last_call", {}) or {})
        at = out.get("fetched_at")
        if isinstance(at, datetime):
            out["fetched_at"] = at.isoformat(sep=" ", timespec="seconds")
        return out

    @staticmethod
    def _prov_from(rec: dict) -> Provenance:
        """把 `_record_call` 的结果摊成 `Provenance`（`as_of`/status 由调用方补）。

        时钟来源映射：`"hybrid"` → ClockSource.HYBRID（探针+本机交叉校验通过）；
        其余 trusted（`"server"`）→ SERVER；降级（`"local"` 等）→ LOCAL。
        降级原因（`clock_note` 的稳定取值）进 notes —— 闭 DEF-018/019 的标注通道。
        """
        info = rec.get("source")
        host, cmd, ctl = (info if isinstance(info, tuple) and len(info) == 3
                          else (None, "", None))
        clock_raw = str(rec.get("fetch_clock") or "local")
        if clock_raw == "server":
            clock = ClockSource.SERVER
        elif clock_raw == "hybrid":
            clock = ClockSource.HYBRID
        else:
            clock = ClockSource.LOCAL
        at = rec.get("fetched_at")
        if not isinstance(at, datetime):
            at = datetime.now()
        notes: list[str] = []
        if rec.get("clock_note"):
            notes.append(rec["clock_note"])
        return Provenance(fetched_at=at, clock=clock, host=host,
                          cmd=str(cmd or ""), ctl=ctl,
                          cached=bool(rec.get("cached")),
                          elapsed=rec.get("elapsed") or 0.0,
                          notes=tuple(notes))
