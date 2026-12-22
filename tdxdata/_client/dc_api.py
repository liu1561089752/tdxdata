# -*- coding: utf-8 -*-
"""数据中心 JSON 通道的调用面 —— `_DcApiMixin`（v0.4 T19）。

`call()`（裸命令+参数/抓包直通）/ `call_cmd()`（按命令目录填参）/
`call_pb()`（PB 通道）/ `get()`（产品名 → Table）/ `_describe_product()`。
所有本地闸门（dead 档、空槽、空参数）都在这三条入口上，共用 `helpers` 里的
模块级校验函数（mixin 之间不互相 import）。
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
    _CHANNEL_OK_HINT, _NO_AS_OF_DC, _PROBE_OK_HINT, _catalog_total, _check_dead_cmd,
    _check_empty_slots, _check_source_params, _cmd_params, _fill, _near_cmd_hint,
    _peer_reset
)


class _DcApiMixin:
    """mixin: _DcApiMixin"""

    def call_cmd(self, cmd: str, *, code: str | None = None,
                 date: str | None = None, params: Any = None,
                 extra: dict | None = None,
                 retry: int = 3, idle: float = 4.0,
                 allow_empty: bool = False,
                 allow_dead: bool = False) -> Table:
        """按**命令目录**里的命令名直接取数 —— 不必自己知道 `ctl` 和参数模板。

        `call()` 要求调用方自己给 `ctl`：而 `ctl` 是服务端的**命令分发键**，填错了
        不报错、只回空包（本库最难自查的一类失败）。本方法是它的"零门槛"版本：
        `ctl` / 参数模板 / 请求体形态全部由 `tdxdata/_engine/ctlmap` 那张**实测表**
        查出来（目录共 800 条命令，其中 524 条带参数模板）。

        ```python
        with tdxdata.Client() as c:
            t = c.call_cmd("HQServ.ZST")                 # 目录里有的命令都能这么叫
            t = c.call_cmd("CWServ.ph_zt_lhb_sy_lhfp",   # 带代码 + 日期的命令
                           code="600519", date="2026-10-30")
        ```

        为什么需要它：产品层只有 `get()` 那 502 条，命令目录有 800 条 ——
        剩下近 300 条以前**只能靠手抄 ctl + 手拼参数**才能用。

        参数怎么来（`params=` 一给，模板**完全不参与**）
        ----------------------------------------------
        1. `params=` 显式给了 → **原样用它**（list / dict / JSON 字符串都行；
           给完整信封 `{"CallName":…,"Params":…}` 也直通），目录模板一个字节都不碰；
        2. 没给 → `ctlmap.params_for(cmd)` 取模板，再 `ctlmap.fill()` 填占位符：
           * `code=` → 填 `@code@` / `#code#`（证券代码，`str`/`int` 都行）；
           * `date=` → 填**整个日期族**（`#date#` `@date@` `#Date#` `#dateTime#`
             `#endDate#` `#today#` `#stockDay#`）。⚠️ **格式由你定**，库不猜：
             同一个"日期"，有的接口要 `20261030`、有的要 `2026-10-30 09:30:00`；
             不给 `date` 就填空串（不保证有数据，也不报错）；
           * `extra=` → 其余占位符，`{占位符原文: 值}`，键要带 `#`/`@`，如
             `{"@hycode@": "010301", "#name1#": "中国平安"}`；
           * 目录里没有这条命令的模板 → 参数就是 `[]`；
        3. `{{searchText}}` 这类是 **App 端 JS 的模板语法**（2 条
           `CWServ.app_keyboard_*`），本库**不填**：要么自己给
           `extra={"{{searchText}}": "…"}`，要么直接给 `params=`；
        4. 另有 **25 条**命令的目录 `params` 存的是**抓包元数据**而不是模板，参数全部
           交给 `ctlmap.params_best_for(cmd)` 的四档语义（细节见 `_cmd_params`）：
           12 条能拿到真参数 / 抓包样本参数（**抓包现场值**：代码、日期、页码），
           13 条缺证据 → 发空参数、**不抛错**（有些命令本来就不收参数）。
           因此 `code=` / `date=` 对它们**不起作用** —— 要换标的请显式给 `params=`；
           其中已经带 `CallName` / `Params` 的整段请求体由 `body_of` 直通，**不会被
           拆包、也不会再包一层**。

        三档状态（`ctlmap.tier_for`；**不是三个新异常类** —— 异常契约不变）
        ----------------------------------------------------------------
        * `verified` —— 本地实测取到过 `rows>0`：正常走；
        * `probe_ok` —— 接口可达、本地只见过空列返回：**照发**；0 行时抛
          `EmptyResult`，消息里补上"接口可达 / 当前条件下无数据 / 不是命令坏"
          （`allow_empty=True` 时这条路径返回空 `Table`，不抛）；
        * `dead` —— 本地实测**连响应都没有**（0 字节回包 / 连接被掐）：**发请求之前**抛
          `NotSupportedError`，一个字节都不发。

        `allow_dead=True`
        -----------------
        跳过上面的 dead 闸、真的发一次。为什么要有：dead 名单**随包的是**
        `tdxdata/_engine/catalog/dead_cmds.json`（**37 条**；素材来自**仓库外**的
        `F:\\TDX\\raw\\catalog\\not_in_app.json` —— 2026-10-31 实机快照，**未随包分发**，
        生成口径 = 该快照**减去**本地实测 `rows>0` 的命令，正向证据优先。
        2026-11-01 真机复验：原名单里 7 条产品命令实测都有数据，已移出（191 → 184）；
        2026-11-20 两轮复核再移出 147 条（184 → 133 → 38 → 37，见 `revived_cmds.json`）），
        App 升级后那条命令可能已经实现了 —— 用户必须能自己解开这个判断。
        跳过后一切照常（服务端说 104 还是 104，只是这次由服务端来说，
        而不是由本地名单替它说）。

        其它
        ----
        `retry` / `idle` / `allow_empty` 语义与 `call()` **完全一致**：本方法就是
        `call()` 的薄壳 —— 发请求 / 缓存 / 限速 / provenance / 异常映射全部走它，
        **没有第二份发送实现**。（自查方法：本方法体里不出现 `_ensure()` / `.ask(` /
        `_pacer` / `_cache` / `socket` —— 这些只该在 `call()` 里；`call_cmd` 里出现
        它们就说明有人复制了一份发送实现。）

        ⚠️ 形态证据等级：①抓包原文重放命中行数 > ②抓包 ∩ `body_form` 双源一致 >
        ③前缀兜底。`CWServ.tzx_filedown` 由 ① 定为裸发（重放 47 行）。

        抛：`NotSupportedError`（不在目录 800 条里 / `dead` 档）、`ParamError`、
        `ServerError`、`EmptyResult`、`RateLimited`、`ConnectionFailed`。
        """
        # ① dead 闸：**发请求之前**（在建连 / 缓存 / 限速任何一道闸门之前）
        _check_dead_cmd(cmd, allow_dead)

        # ② ctl：目录里没有 = 根本不知道往哪儿发。本地报错，别浪费一次 2.2 s 往返
        ctl = ctlmap.ctl_for(cmd)
        if ctl is None:
            raise errors.NotSupportedError(
                "%s 不在库的命令目录里（%s 条，`tdxdata/_engine/catalog/ctl_map.json`）。"
                "命令必须在库的命令目录里（%s 条），可用 `tdxdata.ctlmap.names()` "
                "查看全部、`tdxdata.ctlmap.names('%s')` 只看一个命名空间%s。"
                % (cmd, _catalog_total(), _catalog_total(),
                   cmd.split(".")[0] + "." if "." in cmd else cmd,
                   _near_cmd_hint(cmd)))

        # ③ 参数：显式 params 优先（模板完全不参与）；否则目录模板 + 占位符替换
        if params is None:
            params = _cmd_params(cmd, code=code, date=date, extra=extra)

        # ④ 发送 / 缓存 / 限速 / provenance / 异常映射：**复用 call()**
        try:
            return self.call(cmd, ctl, params, retry=retry, idle=idle,
                             allow_empty=allow_empty, allow_dead=allow_dead)
        except errors.EmptyResult as exc:
            # ⑤ `probe_ok` / `channel_ok` 档：**同一个异常类**，只把话说全
            msg = str(exc)
            if ctlmap.tier_for(cmd) == "probe_ok" and _PROBE_OK_HINT not in msg:
                msg += _PROBE_OK_HINT
            if ctlmap.status(cmd) == "channel_ok" and "通道通" not in msg:
                msg += _CHANNEL_OK_HINT
            if msg != str(exc):
                exc.args = (msg,)
            raise

    def call_pb(self, cmd: str, ctl: int | None = None, args: Any = None,
                *, tries: int = 2) -> Any:
        """调用 PB / 非表格通道（支持 `pb_products()` 40 个产品名或原始命令名）。

        * `cmd` 可给 `pb_products` 键名（如 `"pb_copilot"` / `"expand_list"` / `"pb_zstdde"`），
          也可直接给命令名（如 `"HQServ.PBZSTDDE"` / `"JNLPSE.expandList"`）；
        * `args=None` 时优先用 `pb_products` 登记的参数，其次走 `pb_api.args_for(cmd)`；
          显式传 `dict` / `list` 会自动编码为 UTF-8 JSON，`"Base64:..."` 自动解成二进制；
        * 返回 `(cols, rows)`（表格型 PB）或 `dict` / `list`（JSON 型）或解码 tree。
        """
        import base64
        from .._engine import pb_api as _pb_api

        spec = self._pb_products.get(cmd)
        real_cmd = spec["cmd"] if spec is not None else cmd
        use_ctl = ctl if ctl is not None else (spec["ctl"] if spec is not None else None)
        if use_ctl is None and real_cmd not in _pb_api.PB:
            raise errors.NotSupportedError(
                "%s 不在 pb_products 或 pb_specs 中，且未传入 ctl" % (cmd,))

        payload = args if args is not None else (spec.get("params") if spec is not None else None)
        if payload is None:
            raw_args = None
        elif isinstance(payload, (bytes, bytearray)):
            raw_args = bytes(payload)
        elif isinstance(payload, str):
            raw_args = (base64.b64decode(payload[7:])
                        if payload.startswith("Base64:") else payload.encode("utf-8"))
        else:
            raw_args = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        return _pb_api.call_pb(real_cmd, ctl=use_ctl, args=raw_args, tries=tries)

    def call(self, cmd: str, ctl: int, params: Any = None,
             *, retry: int = 3, idle: float = 4.0,
             allow_empty: bool = False,
             allow_dead: bool = False) -> Table:
        """直接调一条文档里的命令（`cmd` + `ctl` + 参数按命令约定填写）。

        参数 `params` 给 list / dict / str 均可；包装形态由库按命令前缀自动决定
        （`HQServ` 裸发，其余包 `{"Params":…}`）。

        返回 `Table`；失败抛 `ParamError` / `ServerError` / `NotSupportedError`
        / `EmptyResult` / `RateLimited` / `ConnectionFailed`。

        限流策略见 `_engine/pacer.py`：全局匀速 → 被踢则间隔翻倍 → 换服务器冷却。

        `allow_empty=True` 时，"有列无行"（当期无数据）返回空 `Table` 而不抛
        `EmptyResult` —— 批量遍历 502 个产品时用得上。

        `allow_dead=True`：跳过 **dead 档前置拦截**。默认情况下，实测**连响应都没有**
        （0 字节回包 / 连接被掐）的命令在**发请求之前**就抛 `NotSupportedError`
        —— 因为服务端对这类命令只会回空包，走到发送层会被重试逻辑误判成"疑似限流"，
        白等 3 轮退避还把进程级间隔顶上去。名单是 **2026-10-31 的负证据快照**
        （`_engine/catalog/dead_cmds.json`，37 条），App 升级后可能已实现，所以要留这个
        逃生舱；优先级是 `verified > dead`（有 `rows>0` 正证据的命令一律不拦）。
        ⚠️ `get()` 走的就是本方法 —— 所以 dead 档的命令同样会被这道理拦住
        （**2026-11-01 与 2026-11-20 两轮真机复核后 dead 档已不含任何产品命令**：原 7 条 +
        146 条误判项实测都有响应、已移出名单，见 CHANGELOG 与 `catalog/revived_cmds.json`）。

        `cache`（构造时注入）命中时**直接返回、不占限流闸门**；未命中才走 `wait()`。

        语义层（阶段 1）
        ----------------
        返回的 `Table.provenance` 会**补**上 `as_of` / `status` / `fetched_at` / 来源（host/cmd/ctl）/
        `elapsed`（原有键一个不删）。⚠️ 这条通道（数据中心）**回包不带数据日期**，
        所以 `as_of` 是 `None`：要知道数据日请用 `Client.get(...).data_date`
        （从首行 `N001` 推）或 `get()` 补的 `table.provenance.data_date`。
        没有登记过时效口径的命令一律标 `PROVISIONAL`（`judge_unregistered`），
        **绝不默认 FINAL**。
        """
        t0 = time.monotonic()
        # ★ 顺序是契约：dead 闸必须在**建连 / 缓存 / 限速**任何一道闸门之前
        #   （`call_cmd` 也拦了一次 —— 那是给"参数组装之前"留的早退，这里是兜底：
        #    用户可能绕过 `call_cmd` 直接用 `call`）。
        _check_dead_cmd(cmd, allow_dead)
        self._check_cmd_prefix(cmd)         # 漏命名空间前缀 → 本地报错（见方法注释）
        _check_empty_slots(cmd, params)     # 空槽 → 本地报错，别浪费一个 2.2 s 往返
        args = self._session_mod.body_of(cmd, params)

        # ① 缓存命中：闸门都不用进（缓存不是为了绕过限流，是为了根本不发请求）
        ck = None
        if self._cache is not None:
            from .._engine.cache import cache_key

            ck = cache_key(cmd, params, None)
            hit = self._cache.get(ck)
            if hit is not None:
                self._stamp_table(hit, cmd, ctl, host=self._session_host(),
                                  t0=t0, cached=True,
                                  status=timeliness.judge_unregistered(
                                      server_now=self._now()),
                                  as_of=hit.as_of,
                                  status_note="命中缓存：数据本体是上次取的那份，"
                                              "`elapsed` 接近 0、`cached` 为 true",
                                  as_of_note=_NO_AS_OF_DC)
                return hit

        limited_before = self._pacer.limited_events
        last_err: Exception | None = None
        empty_hits = 0

        for attempt in range(max(1, retry + 1)):
            self._pace()                       # 全局匀速闸门（含 sleep）
            try:
                raw = self._ensure().ask(ctl, cmd, args, idle=idle)
            except (OSError, ConnectionError, errors.ConnectionFailed) as e:  # 断连
                last_err = e
                # 第 1 次：同机重连（多为空闲超时/半死连接，换机反而丢好节点）
                # 第 2 次起：换机；**只有"被服务端踢"才计作限流**
                if attempt == 0:
                    try:
                        self._live_session().reconnect()
                    except Exception:                      # noqa: BLE001
                        self._drop_session()
                else:
                    # ★ 只有连接被**重置/中止**才是限流的实证信号。
                    # 历史 bug：这里无条件 `_note_limited()`，于是一次纯"连不上"
                    # （ECONNREFUSED / 离线 / 防火墙）就把进程级间隔从 2.2s 顶到
                    # 上限 12.0s，需要 48 次成功调用（≈9.6 分钟）才回落，
                    # 同进程其它 Client 一起遭殃（DEF-033，实测）。
                    if _peer_reset(e):
                        self._note_limited()               # 间隔翻倍
                    try:
                        self._live_session().switch_host()
                    except Exception:                      # noqa: BLE001
                        self._drop_session()
                continue

            verdict, nrow, ncol, cols, rows, primary = self._session_mod.parse(raw)
            if verdict == "PASS":
                self._pacer.note_ok()
                table = self._make_table(cmd, cols, rows, primary)
                if ck is not None:
                    self._cache_set(ck, cmd, table)
                self._stamp_table(table, cmd, ctl, host=self._session_host(), t0=t0,
                                  status=timeliness.judge_unregistered(
                                      server_now=self._now()),
                                  as_of=None,
                                  status_note=timeliness.UNREGISTERED_NOTE,
                                  as_of_note=_NO_AS_OF_DC)
                return table

            if verdict == "EMPTY_RS":                      # 有列无行 = 当期无数据
                self._pacer.note_ok()                      # 通道是通的，不算限流
                if allow_empty:
                    table = Table(cols=list(primary or cols), rows=[], cmd=cmd)
                    if ck is not None:
                        self._cache_set(ck, cmd, table)
                    self._stamp_table(table, cmd, ctl, host=self._session_host(),
                                      t0=t0,
                                      status=timeliness.judge_unregistered(
                                          server_now=self._now()),
                                      as_of=None,
                                      status_note="有列无行：当期无数据（不是失败）；"
                                                  + timeliness.UNREGISTERED_NOTE,
                                      as_of_note=_NO_AS_OF_DC)
                    return table
                msg = "%s 无数据（有列无行）" % cmd
                if ctlmap.status(cmd) == "channel_ok":
                    msg += _CHANNEL_OK_HINT
                raise errors.EmptyResult(msg)

            if verdict == "EMPTY":
                # 空包可能是「限流静默丢包」，也可能是「命令确实不存在」。
                # 第一次不急着定性：退避重试；连续多轮都空才判 NotSupported。
                empty_hits += 1
                last_err = errors.NotSupportedError("%s 无响应" % cmd)
                if attempt < retry:
                    self._note_limited()                   # 当作疑似限流处理
                    try:
                        self._live_session().switch_host()
                    except Exception:                      # noqa: BLE001
                        self._drop_session()
                    continue
                if empty_hits >= 2 and self._pacer.limited_events > limited_before:
                    raise errors.RateLimited(
                        "%s 连续空包，疑似被限流（当前间隔 %.1fs）；"
                        "也可能是命令名/参数不对 —— 数据中心命令必须带 `CWServ.` 前缀"
                        % (cmd, self._pacer.gap))
                msg = "%s 无响应" % cmd
                if ctlmap.status(cmd) == "channel_ok":
                    msg += _CHANNEL_OK_HINT
                else:
                    msg += "（通道不通）"
                raise errors.NotSupportedError(msg)

            if verdict == "RAW":
                raise errors.ProtocolError(
                    "%s 回包不是 JSON（可能是 protobuf 通道，改用 pb 接口）" % cmd)

            if verdict.startswith("BARE_ERR:"):
                # 服务端把错误说明放进裸数组（DataAggregation.* 的形态）：
                #   [[-1,"调用TGA:…,msg:参数：queryType 为必须项",0,"",""],[],[],[]]
                # 这类回包**不是协议坏**，而是"服务端明确告诉你缺什么/错在哪"，
                # 所以要把原话交出去，别让调用方去猜。
                code = verdict.split(":", 1)[1]
                msg = rows.strip() if isinstance(rows, str) else ""
                raise errors.ServerError(
                    "%s 服务端报错(%s)：%s" % (cmd, code, msg or "（错误体里没有文字说明）"))

            if verdict == "BADJSON":
                # 是合法 JSON，但结构不是 ResultSets 协议形态。历史行为是
                # 裸 `AttributeError` 穿透（`'list' object has no attribute 'get'`），
                # 既不在 errors 体系内，也误导归因。
                raise errors.ProtocolError(
                    "%s 回包是合法 JSON，但不是 ResultSets 协议形态"
                    "（顶层应为对象、且 ResultSets 必须是列表）—— "
                    "通常意味着命令名/参数拼错了，或该命令走的是别的通道"
                    % cmd)

            if verdict.startswith("ERR_"):
                code = verdict[4:]
                if code == "-1002":
                    raise errors.ParamError("%s 参数错误(-1002)" % cmd)
                if code == "-1000":
                    raise errors.NotSupportedError("%s 命令不存在(-1000)" % cmd)
                raise errors.ServerError("%s 执行失败(%s)" % (cmd, code))

            raise errors.TdxError("未知结果 %r" % verdict)

        # 重试用尽：区分「被限流」和「纯粹连不上」
        if self._pacer.limited_events > limited_before:
            raise errors.RateLimited(
                "重试 %d 次仍被限流（当前间隔 %.1fs，已累计限流 %d 次）"
                % (retry, self._pacer.gap, self._pacer.limited_events))
        raise errors.ConnectionFailed("重试 %d 次仍失败：%s" % (retry, last_err))

    def _get_with_params(self, name: str, params: Any,
                         *, allow_empty: bool = False,
                         allow_dead: bool = False) -> Dataset:
        """按**已展开的**请求参数取一个产品（`get()` 去掉占位符替换之后的那一半）。

        为什么单独抽出来（PROD-003）：宏观产品的**每个模式是另一张表**（列名相同、
        语义不同，见 `sections/macro.py`），模式不是 `@code@`/`#date#` 那类占位符，
        而是 `params[0]` 的 p1 子码。`get(**kwargs)` 只能填占位符，填不了子码，
        所以产品层需要一条「参数由调用方给定」的入口。

        `get()` 与本方法**共用同一段管道**（`call()` → 盖 meta → `_describe_product`），
        这样两条路的 provenance 语义不会分叉。
        """
        spec = self._products.get(name)
        if spec is None:
            raise KeyError("没有这个产品：%s（用 products() 查看全部）" % name)
        # 辅助 id（`@jgid@` 等）仍为空串 → 本地 ParamError 带 source.how（不发请求）
        _check_source_params(name, params)
        # ARCH-003：DC-JSON 通路的取数管道**就是** `call()`（cache → pace →
        # transport+retry/switch → codec → 建容器 → 盖 Provenance → log 全在里面），
        # `get()` 是它的语义层加厚（时效判定需要 data_date/prev_trade_date，
        # `_fetch` 的 judge(info) 形态表达不了，故留在 `_describe_product`）。
        table = self.call(spec["cmd"], spec["ctl"], params,
                          allow_empty=allow_empty, allow_dead=allow_dead)
        table.domain = spec.get("domain", "")
        # 整列为 None 的列**保留**、只记账：数据中心产品（尤其 ztqd 涨停清单的
        # 00102 口径）整列空往往是"当日样本还不完整"，那是**数据信号**；
        # 在这里删列就等于把"数据不全"藏起来。判死列请拿多日样本，别只看今天。
        from ..sections.boards import _flag_all_null_cols
        _flag_all_null_cols(table, product=name)
        ds = Dataset(name=name, table=table, params=params)
        self._describe_product(ds)
        return ds

    def get(self, name: str, allow_empty: bool = False, *,
            mapped: bool = False, allow_dead: bool = False, **kwargs) -> Dataset:
        """按产品名取数（502 个产品之一）。

        ```python
        c.get("lhb", date="2026-10-23")
        c.get("holiday")
        ```
        参数按产品声明里的占位符替换（`@code@` / `#date#` / `#dateTime#` / `#SelfStock#` 等，
        可通过 `code=`、`date=`、`SelfStock=`、`searchText=` 或 `extra={占位符: 值}` 传入）。

        `allow_dead=True`：跳过 dead 档前置拦截。dead 名单是**负证据**
        （`_engine/catalog/dead_cmds.json`，**37 条**；素材为 2026-10-31 实机快照，
        生成口径 = 快照**减去**本地实测 `rows>0` 的命令），命中的命令默认在发请求前
        就抛 `NotSupportedError`；确实要探测就给 `allow_dead=True`（关键字原样透传给
        `call()`，没有第二份发送逻辑）。
        注：**2026-11-01 真机复验**后，原名单里那 7 条产品命令（`zcjj` / `xg_xgjx` /
        `queryRandom` / `jjs_jgxq` / `north_jg` / `bxzj_sy_bkbd` / `bxzj_sy_jgbd`）
        实测都有数据、已移出名单（191 → 184）；**2026-11-20** 又按「凡服务端有响应即已实现」
        的口径移出 147 条（184 → 133 → 38 → 37）—— 所以 dead 档**当前不含任何产品命令**，
        `get()` 正常放行。

        语义层（阶段 1）
        ----------------
        返回的 `Dataset.table.provenance` 除 `call()` 那几项外，还会补上**按产品登记的时效口径**：
        `status`（`enums.Status`）、`data_date`（从首行 `N001` 推，推不出就是 `None`）。
        已登记：`lrmx`/`north` 是 T+1（`delayed`）、`ztqd` 盘中是 `pending`。
        没登记的产品标 `provisional` —— **不默认 FINAL**（unknown ≠ 0），
        且 `status_note` 会直说"台账里没有时效声明、无法判定"，不会让人误以为
        库"判定过"它是盘中值。

        `mapped=True`（选开，阶段 B）
        ----------------------------
        产品若在 `sections/mapping.py::FIELD_MAP` 登记过列义，则返回**标准字段**：
        `cols` 是标准字段名，原值仍逐行在 `row["raw"]` 里（一个都不丢）；`meta`
        的语义 5 键与 `data_date` 推断不受影响。未登记列义的产品传 `mapped=True`
        抛 `ValueError`（**不静默给原始列** —— 那会让人以为映射生效了）。
        **默认 False**：`get()` 的"原始列"契约一个字节都不变。
        """
        spec = self._products.get(name)
        if spec is None:
            raise KeyError("没有这个产品：%s（用 products() 查看全部）" % name)
        ds = self._get_with_params(name, _fill(spec["params"], kwargs, name),
                                   allow_empty=allow_empty,
                                   allow_dead=allow_dead)
        if mapped:
            from ..sections import mapping as _mapping
            if name not in _mapping.FIELD_MAP:
                raise ValueError(
                    "产品 %r 没有登记列名映射（sections/mapping.py::FIELD_MAP），"
                    "不能 mapped=True；要么去掉 mapped 拿原始列，要么先把列义登记进去"
                    % (name,))
            # ⚠️ 次序：先 `_describe_product`（它要从首行 `N001` 推 `data_date`），
            # 再 apply —— `mapping.apply` 会把 `N001` 改成标准字段名。
            # meta（已落 `data_date`/`as_of`/`status`）由 apply 原样继承。
            ds.table = _mapping.apply(ds.table, name)
        return ds

    def _describe_product(self, ds: Dataset) -> Dataset:
        """给产品的 `Table.provenance` 补上时效/数据日（**只加不删**，自身不抛错）。"""
        info = self._now()
        data_date = ds.data_date                    # 先按 N001 推，再落进出处
        prev = self._prev_trade_date()
        try:
            status = timeliness.judge_product(
                ds.name, data_date, server_now=info, prev_trade_date=prev)
        except (KeyboardInterrupt, SystemExit, GeneratorExit):
            raise
        except BaseException as exc:                        # noqa: BLE001
            status = timeliness.judge_unregistered(server_now=info)
            info = info._replace(note="%s; 时效判定自身抛 %s，降级为 provisional"
                                        % (info.note or "judge_product 失败",
                                           type(exc).__name__))
        notes = []
        if ds.name.strip().lower() not in ("lrmx", "north", "ztqd"):
            notes.append(timeliness.UNREGISTERED_NOTE)
        # 已登记产品的**证据型**说明（能复核"为什么这么判"，不是只给个枚举值）
        evidence = timeliness.PRODUCT_EVIDENCE.get(ds.name.strip().lower())
        if evidence and status is Status.DELAYED:
            notes.append(evidence)
        if prev is None:
            notes.append("无法确定上一交易日（日线探针没取到），时效判定已降级")
        if info.note:
            notes.append(info.note)
        # 这张表没走过 `call()`（单测里直接造的表、或 `allow_empty` 之外的路径）：
        # 把时钟来源补上，否则下游分不出 `fetched_at` 可不可信。
        base = ds.table.provenance
        if base is None or base.clock is None:
            clock_raw = str(info.clock or "local")
            clock = (ClockSource.SERVER if clock_raw == "server"
                     else ClockSource.HYBRID if clock_raw == "hybrid"
                     else ClockSource.LOCAL)
            base = Provenance(fetched_at=info.at, clock=clock, cmd=ds.name)
            if clock is not ClockSource.SERVER:
                notes.append("local-clock-fallback")
        base = base._replace_for(
            status=(status.value if isinstance(status, Status) else status),
            data_date=data_date.isoformat() if data_date else None,
            as_of=data_date.isoformat() if data_date else None,
        ).with_notes(*notes)
        ds.table.provenance = base
        return ds
