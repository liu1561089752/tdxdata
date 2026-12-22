# -*- coding: utf-8 -*-
"""发请求之前的本地闸门 —— `_GuardMixin`（v0.4 T17）。

命令名缺前缀 / 进程级限流闸门。同族的模块级校验函数（`_check_dead_cmd` /
`_check_empty_slots` / `_check_source_params` / `_cmd_params` 等）落在
`_client/helpers.py`：所有 mixin 都要调它们，而 mixin 之间不许互相 import。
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


class _GuardMixin:
    """mixin: _GuardMixin"""

    def _check_cmd_prefix(self, cmd: str) -> None:
        """命令名漏了命名空间前缀时**发请求前**就报错。

        2026-10-30 实测（同一时刻、同一通道）：

        | 调用 | 结果 |
        |---|---|
        | `get("tdxrb_qh")` | 100 行（内部用的是 `CWServ.ph_tdxdatacenter_tdxrb_qh`）|
        | `call("ph_tdxdatacenter_tdxrb_qh", 34, [])` | 连续空包 → 抛 `RateLimited`，耗 40 s |
        | `call("CWServ.ph_tdxdatacenter_tdxrb_qh", 34, [])` | 100 行 |

        也就是说：**漏前缀的后果是"空包 + 误报限流"**，最容易把人带到"是不是被限流了"
        这条错路上（本轮之前所有 `RateLimited` 都该用这个假设重新看一遍）。
        这里花 502 次字符串比较，换掉一次 40 秒的错方向重试。
        """
        if "." in cmd or ":" in cmd:          # 已带命名空间（CWServ./HQServ:/DataAggregation.）
            return
        for spec in self._products.values():
            full = str(spec.get("cmd", ""))
            if full.endswith("." + cmd):
                raise errors.ParamError(
                    "%s 少了命名空间前缀，应写成 %s"
                    "（数据中心命令要带 `CWServ.`，PB 命令形如 `HQServ:PBFXT`）。"
                    "漏前缀时服务端只回空包，会被重试逻辑误报成限流 —— 所以在这里先拦住。"
                    % (cmd, full))

    # ── 底层调用 ──────────────────────────────────────────────────────────

    def _pace(self) -> None:
        """走**进程级**匀速闸门（不是本实例私有时钟）。

        这样同一进程里开多个 Client 也不会把请求频率叠加起来 ——
        服务端限流是按**来源 IP** 算的，不是按 Client 对象算的
        （这也正是"多开连接换不来多份配额"的原因）。

        调用形态恒为 `wait()`（**不传 `host=`**），所以
        `golden_runner._NoPacer` 那种只实现 `wait(self)` 的假闸门照样能用。
        """
        self._pacer.wait()

    def _note_limited(self) -> float:
        """记一次限流（全局间隔翻倍）。"""
        return self._pacer.note_limited()
