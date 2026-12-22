# -*- coding: utf-8 -*-
"""统一取数管道 —— `_PipelineMixin`（v0.4 T18，ARCH-003）。

`_FetchSpec` 的声明式描述 + `_fetch()` 的 6 步样板（cache → transport → codec →
建容器 → 判时效 → 盖 Provenance → 记账）。`_FetchSpec` 同时挂在 mixin 上，
所以 `Client._FetchSpec` / `c._FetchSpec` 的旧用法不变。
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


def _ragged_note(table):
    """列名数 ≠ 行长时给出 `(note, extra)`；正常表返回 `(None, {})`（挖掘轮 M8）。

    为什么要进 `provenance`：这类表**看起来完全正常**（`status=FINAL`、列名齐全、
    `row["code"]` 也能取到值），但值可能整体错位 —— 语料里 2529 条表有 424 条
    （16.8%）属于这类，涉及 70 个命令。不报出来就等于默认"错列也是对的"。
    """
    if table.ragged is None:
        return None, {}
    n_cols, n_vals = table.ragged
    return ("列名 %d 个 ≠ 行长 %d 个：**按列名读值不可信**（`zip` 只按前缀对齐，"
            "头部多列名时整行左移；尾部多列名时那些列恒为 None）。"
            "请按位置读（`row[i]`）或先核对对齐方式 —— 见 notes/12"
            % (n_cols, n_vals),
            {"ragged_cols": [n_cols, n_vals]})


# ── ARCH-003：统一取数契约（FetchSpec + _fetch 管道）─────────────────
#
# 33 个公开方法曾经各自手写同一段 6 步样板：
#   t0 = time.monotonic() → 传输调用 → 编解码/建容器 →
#   时效判定 → 盖 Provenance → 返回。
# 横切重复的实测数（迁移前）：`t0 = time.monotonic()` ×15、
# `timeliness.judge_*` ×22、`_stamp_table` ×10、`_record_call` ×9、
# `_finish_series` ×8。
# `_fetch(spec)` 把这 6 步收口成**一处**；公开方法的差异全部落进
# `FetchSpec` 的声明字段里（见各方法的调用点）。
@dataclasses.dataclass(frozen=True)
class _FetchSpec:
    """一次取数的**声明式描述**（ARCH-003）。

    `_fetch()` 按它跑管道：cache → pace（由传输层自管）→ transport →
    codec → 建容器 → 判时效 → 盖 Provenance → 返回。

    字段
    ----
    cmd / ctl : 通道名与命令码（进 Provenance 的来源凭据）。
    transport : **零参可调用**，真正发请求的那一步（返回任意 codec 的输入）。
        重试/换机语义**在传输层内部**（DC-JSON 是 `call()` 的 2×3s 循环；
        PB 是 `datacenter._send` 的既有重连），`_fetch` **不**再包一层 ——
        与批次 A 的判据逐位一致（断网 <6s、异常全 typed）。
    codec : 传输回包 → (cols, rows) 或容器行；`None` = 传输层已直接给出。
    shape : `"table"`（Table）/ `"table_empty_ok"`（有列无行不抛）/
        `"series"`（Bars/Quotes/Ticks/Minutes 容器）。
    empty_msg : 空结果的异常文案（`shape != table_empty_ok` 且 0 行时抛
        `EmptyResult`）。
    as_of : 数据时刻 / 时刻说明（str 或 None）。
    as_of_note : `as_of` 拿不出时的说明（进 `provenance.notes`）。
    judge : 时效判定器（接收 `NowInfo`，返回 `Status`）；默认快照口径
        （`CLOSE_CUTOFF`）。**ARCH-002 的类型锁不变**：只收 NowInfo/Provenance。
    extra : 盖到 `provenance.extra` 的结构化旁证（None 值键不收）；
        **可给可调用** —— 参数是 transport() 的回包，返回 extra dict
        （旁证常取自回包本身，如 `block_status`）。
    notes : 盖到 `provenance.notes` 的说明文本（str / list / callable(got)）。
    table_cmd : Table 对外落的 `cmd`（缺省用 `cmd`）。
    """

    cmd: str
    ctl: int
    transport: Any = None
    codec: Any = None
    shape: str = "table"
    empty_msg: str = ""
    as_of: Any = None
    as_of_note: str = ""
    judge: Any = None
    extra: Any = None
    notes: Any = None
    table_cmd: str = ""


class _PipelineMixin:
    """mixin: _PipelineMixin"""

    #: 让 `Client._FetchSpec` / `c._FetchSpec` 继续可用（原为 Client 内嵌类）。
    _FetchSpec = _FetchSpec

    def _cache_set(self, key, cmd: str, table) -> None:
        """写缓存：`cache="auto"` 时按命令查实测 TTL；查不到（=0）就**不写**。

        TTL 的依据是抓包实测的"数据多久变一次"（`data/cache-ttl.json`），
        不是拍脑袋的统一值 —— 宏观表滞后 293 天、当日涨跌停 0 天，差三个数量级。
        """
        auto = getattr(self, "_cache_auto", False)
        if not auto:
            self._cache.set(key, table)
            return
        from .. import caching as _caching
        ttl = _caching.ttl_for_cmd(cmd)
        if ttl <= 0:
            return                      # 当日数据：不缓存（宁可慢，不可把旧数当新数）
        self._cache.set(key, table, ttl=ttl)

    def _stamp_table(self, table: Table, cmd: str, ctl, *, host, t0,
                     cached: bool = False, status=None, as_of=None,
                     status_note: str | None = None,
                     as_of_note: str | None = None,
                     data_date: str | None = None) -> Table:
        """给 `Table` **补**语义层出处（`provenance`；原有键不删，走合并）。"""
        rec = self._record_call(cmd, ctl, host=host, t0=t0, cached=cached)
        base = table.provenance or self._prov_from(rec)
        notes: list[str] = []
        if rec.get("clock_note") and base.clock is not ClockSource.SERVER:
            if rec["clock_note"] not in notes and rec["clock_note"] not in base.notes:
                notes.append(rec["clock_note"])
        if rec.get("status_conflict"):
            notes.append(rec["status_conflict"])
        ragged_note, ragged_extra = _ragged_note(table)
        if ragged_note:
            notes.append(ragged_note)
        if status_note:
            notes.append(status_note)
        if as_of_note:
            notes.append(as_of_note)
        base = base._replace_for(
            status=(status.value if isinstance(status, Status) else status),
            as_of=as_of,
            data_date=data_date if data_date is not None else base.data_date,
            cached=bool(cached) if cached else base.cached,
        ).with_notes(*notes)
        if ragged_extra:
            base = base.with_extra(**ragged_extra)
        table.provenance = base
        return table

    def _finish_series(self, container, rec: dict, *, as_of, status,
                       as_of_note: str | None = None,
                       **extra) -> object:
        """给 `Series` 容器补 provenance（出处一等字段）。

        数据信号（`status` / `as_of`）进**结构化字段**；`as_of_note` /
        时钟降级 / 判定冲突进 `notes`；其余口径凭据（`provisional`、
        `missing_cols`、`pages`、`requested`…）走 `**extra` 进 `provenance.extra`。
        """
        base = self._prov_from(rec)
        notes: list[str] = []
        if rec.get("clock_note"):
            notes.append(rec["clock_note"])
        if rec.get("status_conflict"):
            notes.append(rec["status_conflict"])
        if as_of_note:
            notes.append(as_of_note)
        prov = base._replace_for(
            status=(status.value if isinstance(status, Status) else status),
            as_of=as_of,
        ).with_notes(*notes)
        if extra:
            prov = prov.with_extra(**{
                k: v for k, v in extra.items() if v is not None})
        container.provenance = prov
        return container

    def _fetch(self, spec: "Client._FetchSpec") -> Any:
        """**统一取数管道**（ARCH-003）：

        `cache → transport（内含 pace/retry/switch）→ codec → 建容器 →
        判时效 → 盖 Provenance → log（_record_call）`。

        为什么 retry/换机不在这一层：DC-JSON 通路的重试循环（同机重连 1 次 +
        换机 + `_peer_reset` 判限流 + `EMPTY` 退避）就在 `call()` 里，PB 通路在
        `datacenter._send` —— 把它再包一层会变成两层退避叠加，批次 A 的
        「断网耗时 <6s / 异常全 typed」判据就守不住了。`_fetch` 只收口
        **样板**（t0/判定/盖戳/记账），不动传输语义。

        `spec.transport()` 的返回形态按 `spec.shape`：
          · `table*` —— transport() 回 `(cols, rows)`（或 codec 中间态），
            `_fetch` 组 `Table` 并盖戳；
          · `series` —— transport() 直接回容器（Bars/Quotes/…），0 行抛
            `EmptyResult`（`empty_msg` 给文案）。
        """
        t0 = time.monotonic()
        # judge 接收 NowInfo（DEF-019 类型锁的调用面）；默认快照口径无参判定
        if spec.judge is not None:
            info = self._now()
            status = spec.judge(info)
        else:
            info = None
            status = self._snapshot_status()

        if spec.shape in ("table", "table_empty_ok"):
            got = spec.transport()
            rec = self._record_call(spec.cmd, spec.ctl,
                                    host=self._pb_host(), t0=t0)
            shaped = spec.codec(got) if spec.codec is not None else got
            if isinstance(shaped, dict):
                # codec 高级形态：{"cols":…, "rows":…, "notes":…, "extra":…}
                cols, rows = shaped["cols"], shaped["rows"]
                extra = shaped.get("extra")
                notes = shaped.get("notes")
                as_of = shaped.get("as_of", spec.as_of)
            else:
                cols, rows = shaped
                extra = (spec.extra(got) if callable(spec.extra) else spec.extra)
                notes = (spec.notes(got) if callable(spec.notes) else spec.notes)
                as_of = (spec.as_of(got) if callable(spec.as_of) else spec.as_of)
            table = Table(cols=list(cols), rows=rows,
                          cmd=spec.table_cmd or spec.cmd)
            if not table.rows and spec.shape == "table":
                raise errors.EmptyResult(spec.empty_msg or spec.cmd)
            self._finish_table(table, rec, status=status,
                               as_of=as_of,
                               as_of_note=spec.as_of_note or None,
                               notes=notes, extra=extra)
            return table

        # series 形状：transport 直接给容器（或 codec 再给 (容器, as_of)）
        got = spec.transport()
        rec = self._record_call(spec.cmd, spec.ctl, host=self._pb_host(), t0=t0)
        out, as_of = (spec.codec(got) if spec.codec is not None
                      else (got, spec.as_of))
        # empty_msg=None 的 series 通道允许"空也原样回"（如 get_quotes on_missing=skip）
        if not out and spec.empty_msg is not None:
            raise errors.EmptyResult(spec.empty_msg or spec.cmd)
        self._finish_series(
            out, rec, as_of=as_of, status=status,
            as_of_note=spec.as_of_note or None,
            **(spec.extra or {}))
        return out

    def _finish_table(self, table: Table, rec: dict, *, status,
                      as_of=None, as_of_note: str | None = None,
                      notes=None, extra=None) -> Table:
        """`_stamp_table` 的声明式入口（ARCH-003）：盖 status/as_of/notes/extra。

        `_fetch` 的 table 分支用它；与 `_stamp_table` 的差别：出处记录 `rec`
        由 `_fetch` 统一取好传进来（不再各自 `time.monotonic()`）。
        """
        base = table.provenance or self._prov_from(rec)
        all_notes: list[str] = []
        if rec.get("clock_note") and base.clock is not ClockSource.SERVER:
            if rec["clock_note"] not in base.notes:
                all_notes.append(rec["clock_note"])
        if rec.get("status_conflict"):
            all_notes.append(rec["status_conflict"])
        if as_of_note:
            all_notes.append(as_of_note)
        if isinstance(notes, str):
            if notes:
                all_notes.append(notes)
        else:
            all_notes.extend(notes or [])
        ragged_note, ragged_extra = _ragged_note(table)
        if ragged_note:
            all_notes.append(ragged_note)
        merged_extra = dict(extra or {})
        merged_extra.update(ragged_extra)
        kw: dict[str, Any] = {"as_of": as_of}
        # status=None = 「判定延后」：保留 base 上已有的 status（如 call() 的
        # judge_unregistered），不许被管道覆盖成 None。
        if status is not None:
            kw["status"] = (status.value if isinstance(status, Status) else status)
        table.provenance = base._replace_for(
            **kw).with_notes(*all_notes).with_extra(**merged_extra)
        return table

    @staticmethod
    def _make_table(cmd: str, cols, rows, primary) -> Table:
        """把协议层回包组成 `Table`，并**保证列名与取值严格对齐**。

        服务端回多个 `ResultSet` 时，`spec/06 §2.5.7` 的"列数"口径是**并集**，
        而并集通常比主表宽（`ph_agf10_cw_zcfzb` 是 82 vs 81）。
        拿并集去 `zip` 行值会把整行错一位 —— 静默错列，比抛错更坏。
        所以：`Table.cols` 用**主表自己的列名**（`primary`），
        并集原样留在 `provenance.extra["cols_union"]`，信息一点不丢。

        另一个坑：主表列名**可能重名**（同一 ResultSet 里两个 `N001`）。
        直接 `dict(zip(...))` 会把它们合成一列、**静默丢值**。
        这里给重名的第 2、3… 次出现加 `_2`/`_3` 后缀，原样清单记进
        `provenance.extra["cols_dedup"]` —— 宁可变个名字，也不丢数据。
        """
        names = list(primary or cols or [])
        extra: dict[str, Any] = {}
        if list(cols or []) and list(cols) != names:
            extra["cols_union"] = list(cols)
            extra["cols_source"] = "primary"      # 并集比主表宽时，列名以主表为准

        if len(set(names)) != len(names):
            seen: dict[str, int] = {}
            fixed = []
            for n in names:
                seen[n] = seen.get(n, 0) + 1
                fixed.append(n if seen[n] == 1 else "%s_%d" % (n, seen[n]))
            extra["cols_dedup"] = names
            names = fixed

        return Table(cols=names, rows=rows, cmd=cmd,
                     provenance=Provenance(
                         fetched_at=datetime.now(),
                         clock=ClockSource.LOCAL, cmd=cmd,
                         extra=extra) if extra else None)


