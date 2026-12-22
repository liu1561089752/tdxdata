# -*- coding: utf-8 -*-
"""`tdxdata.Client` —— 库的唯一入口。

用法
----
    import tdxdata

    with tdxdata.Client() as c:
        bars = c.get_bars("600519", period="day", count=5)      # list[Bar]
        mins = c.get_minutes("600519")                          # list[MinutePoint]
        t    = c.get("lhb", date="2026-10-23")                  # Table（502 个产品之一）
        cols, rows = c.call("CWServ.ph_datacenter_hg_holiday", 0x21, ["001", "1"])

线程模型：**同步**。7615 是「握手 + 慢速串行」协议，真瓶颈在服务端限流，
异步/并发收益极小，反而容易触发断连（实测 10053/10054）。需要异步的调用方
在外层用 `asyncio.to_thread` 即可，不必让库承担两套实现。

并发（2026-10 起**已删除**）
---------------------------
本库**不再提供并发取数**。曾有 `Client(concurrency=2..4)`：建 N 条 lane、
每条钉一台服务器、用 per-host 槽位分摊配额。**已按实测结论删除**：

| 轮次 | 耗时 | `limited_events` 增量 | 结果 |
|---|---|---|---|
| 串行 `concurrency=1` | **68.64 s**（439 行 × 8 列，31 次调用） | **+0** | 全部成功 |
| 并发 `concurrency=4` | **未达成**：头 5 秒即被重置，之后 175 s 内 0 次成功 | **+3**（间隔 2.2→12.0，3 台进冷却） | 全失败 |

结论：**配额按来源 IP 算，不按「IP × 服务器」算**。4 台服务器并没有换来 4 份配额，
只换来 4 份被判超频的机会。而该特性还带来一个**永久死锁**
（`lane.lock` 不可重入 + `_run_in_lane` 持锁调用 `_ensure` 再取同一把锁），
`get_market_stat("industry")` 一调就挂住、无超时无提示。

要更快只有两条路：**减少调用次数**，或**跨进程/跨机分摊**（后者需自行验证配额口径）。
"""
from __future__ import annotations

import dataclasses
import json
import os
import threading
import time
import warnings

from ._engine import pacer as _pacer_mod   # 只为取 BASE_GAP 这个唯一事实源
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from typing import Any

from . import _core, errors, series_kinds, symbols, timeliness
from . import _logging as _logging_mod
#: 命令目录查表层（`ctl` / 参数模板 / 三档状态 / 实测形态）。**只读**：
#: 本模块只 `ctl_for` / `params_for` / `fill` / `tier_for` / `names` / `stats`，
#: 绝不写它（那张表是 M1 的域，数据在 `_engine/catalog/ctl_map.json`）。
from ._engine import ctlmap
from .calendar import TradeCalendar
from .master import SecMaster
from .sections.macro import Macro as _Macro
from .enums import Adjust, KlinePeriod, Status
from .models import (
    Bar, Bars, Dataset, MinutePoint, Minutes, ProductInfo, Provenance,
    Quote, Quotes, Table, Tick, Ticks, ClockSource,
)
from .timeliness import FINAL_CUTOFF_HHMM, NowInfo
from ._client.catalog import _CatalogMixin
from ._client.dc_api import _DcApiMixin
from ._client.market_kline import _KlineMixin
from ._client.market_quotes import _QuotesMixin
from ._client.sections_api import _SectionsMixin
from ._client.pipeline import _PipelineMixin, _FetchSpec, _ragged_note
from ._client.state import _StateMixin
from ._client.guard import _GuardMixin
from ._client.helpers import (  # 拆分后再导出（旧 `tdxdata.client.xxx` 全部可用）
    _ADJUST_CODE, _ADJUST_NAME, _CAP_FIELD, _CHANNEL_OK_HINT, _DEAD_SNAPSHOT_DATE,
    _DEFAULT_GAP, _EMPTY_CONTAINERS, _IND_DEFAULTS, _IND_DEFAULT_PARAMS, _IND_NAMES,
    _INTRADAY, _NOT_IMPL, _NO_AS_OF_DC, _NO_PARAMS, _PERIOD_DEAD, _PERIOD_STR, _PLACEHOLDERS,
    _PROBE_OK_HINT, _RESET_CODES, _adjust_code, _bar_as_of, _breadth_unknown_msg,
    _catalog_total, _check_dead_cmd, _check_empty_slots, _check_source_params, _cmd_params,
    _collect_ticks, _f, _fill, _hhmm, _i, _indicator_columns, _near_cmd_hint, _num_or_none,
    _parse_stamp, _peer_reset, _quote_from_page_row, _quote_from_row, _stamp,
    _tick_from_row, _vol_kind, _vol_to_hand, set_default_date
)

__all__ = ["Client"]

_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "products.json")

#: `products.json` 的**进程级只读缓存**（ENG-014）：键固定为 `products` / `pb_products`。
#: 为什么不用 `@lru_cache`：① 测试要能 monkeypatch 成 `{}` 复现"首读"路径；
#: ② `_catalog()` 里的错误信息要带路径，`lru_cache` 会把异常也缓存住，不利于诊断。
_CATALOG: dict = {}




def _catalog() -> dict:
    """读一次 `products.json` 并缓存（**跨 Client 共享**，值只读）。

    502 条产品规格随包发布、运行期不会变，所以"每个 Client 重读一次"是纯浪费
    （77 KB + 一次 JSON 解析 ≈ 1.5 ms/实例）。返回值里的两个 dict **不许原地修改**。
    """
    if not _CATALOG:
        if not os.path.exists(_DATA):
            raise errors.TdxError("产品数据缺失：%s" % _DATA)
        with open(_DATA, encoding="utf-8") as f:   # 必须 with：裸 open 会漏句柄
            payload = json.load(f)
        _CATALOG["products"] = payload.get("products", {})
        _CATALOG["pb_products"] = payload.get("pb_products", {})
    return _CATALOG

#: 「命令名 → 参数模板」索引（懒建一次，之后 O(1)）。
#: 别在每次取数时线性扫 502 条产品 —— 那是每请求 40 µs 的白烧。
_CMD_TEMPLATES: dict = {}


def _templates() -> dict:
    """把台账里"参数是位置数组"的产品收成 `{cmd: params}`（只读，勿改）。"""
    if not _CMD_TEMPLATES:
        try:
            for _spec in _catalog()["products"].values():
                cmd = _spec.get("cmd")
                params = _spec.get("params")
                if cmd and isinstance(params, list):
                    _CMD_TEMPLATES.setdefault(cmd, params)
        except Exception:               # noqa: BLE001  ← 台账读不出来不该挡住发请求
            pass
    return _CMD_TEMPLATES


#: 容器/表 `meta` 里**允许出现**的键（阶段 1 语义层）。
#:
#: ⚠️ 这份清单是**契约**，不是风格偏好：
#: `tests/golden_runner.ALLOWED_ADDED_KEYS` 与
#: `tests/test_golden_contract.ALLOWED_ADDED_KEYS` 各写了一份同样的键，
#: 黄金样本回放逐字段比对时只放行这些"新增键"。多写一个键 → 23 份样本全报差异。
#: 要扩键必须**三处一起改**。
#:
#: 分两组：
#:   · **数据信号**：`as_of` / `fetched_at` / `status` / `provisional` / `data_date`
#:     —— 这些是"能不能拿这批数下结论"的依据，**只许放在结构化字段里**；
#:   · **来源凭据**：`source` / `elapsed` / `fetch_clock` / `clock_note` /
#:     `status_note` / `as_of_note` —— 记录"这个数是哪来的、时钟可不可信"。
#:     ⚠️ `fetch_clock` 是**一等字段**（`"server"` / `"local"`），不是自由文本；
#:     `*_note` 只承载"为什么"，**绝不承载唯一信息**（删掉它，结论仍要从
#:     `as_of`/`status`/`fetch_clock` 拿得到）。
# ── ARCH-002：meta dict 公开面已移除 ──────────────────────────────────────
# 旧 `META_KEYS` / `META_SOURCE_KEYS` 随 ARCH-002 的 meta dict 公开面移除一并删除：
# 出处凭据是一等字段 `Provenance`（`tdxdata/_provenance.py`）。
# 说明性文本（status_note / as_of_note / clock_note）进 `provenance.notes`；
# 结构化旁证（cols_union / missing_cols / requested …）进 `provenance.extra`。



class Client(_DcApiMixin, _CatalogMixin, _GuardMixin, _StateMixin,
             _PipelineMixin, _KlineMixin, _QuotesMixin, _SectionsMixin):
    """通达信 7615 数据客户端（同步，可作上下文管理器）。

    参数
    ----
    host : str | None
        指定单台服务器；不给则用内置服务器轮询。

        ⚠️ 它同时作用于**两条独立性很高的通路**（2026-10 修 `DEF-048`）：

        | 通路 | 受影响的接口 | 生效方式 |
        |---|---|---|
        | 数据中心 JSON | `get` / `get_f10` / `get_finance` / `get_boards` / `call` … | 本实例的 `Session` |
        | **PB**（protobuf） | `get_bars` / `get_minutes` / `get_quotes` / `get_ticks` / `get_breadth` / 分页 … | `datacenter.set_preferred_host()` |

        ⚠️ PB 通路是**一条进程级持久连接**（`datacenter._CONN`，本来就是模块级
        单例），所以这条主机偏好也是**进程级**的：同进程里**后建**的
        `Client(host=…)` 会覆盖前一个（并丢掉旧连接）；传 `host=None`（默认）
        **不会**清掉已有偏好。要显式清除请调
        `datacenter.set_preferred_host(None)`。

        ⚠️ 修之前 PB 通路**完全无视** `host=`，照样连内置服务器且没有任何提示 ——
        想钉住镜像/代理/抓包目标的人会拿到别处的数据。
    timeout : float
        单次收发超时（秒）。
    gap : float
        两次命令之间的最小间隔（秒）。**默认 2.2**，低于 2 会被限流。
    cache : TTLCache | None
        **默认 None = 不缓存**（保持"每次都真的去服务端"这一可预测语义）。
        需要减少重复请求时显式传一个缓存对象，例如
        `Client(cache=tdxdata._engine.cache.TTLCache(ttl=300))` ——
        命中缓存**不占用限流闸门**（未命中才 `wait()`）。

    语义层（阶段 1）与它的**取数成本**
    ---------------------------------
    每个返回值都带"这是什么时刻的、是不是最终值"（`meta` 见 `META_KEYS`；
    容器还有 `Bars/Quotes/Ticks/Minutes` 上的只读属性）。为此需要两样外部事实：
    ① **服务器当前时刻**（判断"今天这根走完没有"）；② **上一交易日**（判断 T+1 产品）。
    两者都**懒取 + 缓存**，且都可以注入假时钟：

    | 事实 | 取法 | 成本 |
    |---|---|---|
    | 服务器时刻 | 一条 `PBCombHQ` 只问 `999999` 的 `HqDate`+`HqTime` | 首次 1 次请求，之后锚点+单调增量，**超 30 分钟**才重取 |
    | 上一交易日 | `get_bars("999999", count=2)` 的两根日期 | 每个服务器日 **1 次**（取不到就降级，不重试刷屏） |

    ⚠️ 上面两次请求是本库**唯一**会"自己多发"的取数。它们受
    `clock_probe`（keyword-only，**默认 `True`**）控制：传 `clock_probe=False`
    就**一次探针都不发**（连"上一交易日"也不去取），此时
    `Provenance(clock=LOCAL)` 且降级 note 为 `"local-clock-disabled-by-user"`
    （刻意与"探针失败"的 `"local-clock-fallback"` 区分，两者原因不同），
    时效判定照旧按保守档降级。**不许让用户在不知情时多花配额**。

    ⚠️ 取不到就**降级并标注**（`Provenance.clock=LOCAL` + 降级 note），且时效判定自动更保守 ——
    **绝不拿本机时钟冒充服务器时刻而不标注**。
    ⚠️ 用 `Client.__new__` 造的裸对象（测试里那种）**不会**为补 meta 而联网。

    并发（**已删除**，2026-10）
    -------------------------
    本类**没有任何并发参数**。曾经存在的 `concurrency=2..4` 已按实测结论移除：
    服务端配额按**来源 IP** 算（4 台服务器换不来 4 份配额），实测并发 4 条 lane
    在头 5 秒就被重置、之后 175 秒 0 次成功；而且它还带一个永久死锁
    （`get_market_stat("industry")` 一调就挂住）。详见模块 docstring 的表。

    因此 `rate_stats()` 里的 `concurrency*` / `lanes` 三个键**恒为 1 / 1 / []**，
    只为保持快照结构稳定而保留。

    线程安全（**能跑，但没有承诺**）
    ------------------------------
    多线程共用**同一个** `Client` 是安全的**仅限于结果正确性**：串行化来自
    `Session` 内部那把 `RLock`（一根 socket 不会被两个线程同时写）。
    `Client` 自身**没有**加锁 —— `_last_call` / `_cal` / `_clock` 都是裸可变状态。
    要并发请**每个线程一个 `Client`**，且注意 `pacer` 是进程级单例
    （同一进程里多个 Client 共享同一份退避状态）。
    """

    def __init__(self, host: str | None = None, timeout: float = 15.0,
                 gap: float = _DEFAULT_GAP, cache=None, *,
                 clock_probe: bool = True,
                 strict_symbols: bool = False):
        from ._engine import session as _session

        from ._engine import pacer as _pacer

        from ._engine import datacenter as _dc

        self._dc_mod = _dc
        self._session_mod = _session
        if host:
            # ★ PB 通路是进程级连接，主机偏好只能登记到 datacenter（DEF-048）。
            #   不登记的话 `Client(host=…)` 对 K 线/分时/快照/逐笔/涨跌家数全无影响。
            _dc.set_preferred_host(host)
        self._pacer = _pacer.get_pacer(base_gap=gap)   # 进程级单例
        self._sess = None                 # 懒建连
        self._ensure_lock = threading.Lock()   # 防多线程重复建连
        self._host = host
        self._timeout = timeout
        self._gap = gap
        # 缓存三态（2026-10-29）：
        #   None       = 不缓存（默认，行为与旧版一字不差）
        #   "auto"     = 按命令查实测 TTL（`data/cache-ttl.json`，见 `tdxdata.caching`）
        #   TTLCache   = 用你给的那个对象（TTL 由它自己定，语义不变）
        if isinstance(cache, str) and cache.strip().lower() == "auto":
            from . import caching as _caching
            self._cache = _caching.auto_cache()
            self._cache_auto = True
        else:
            self._cache = cache
            self._cache_auto = False
        self._products: dict[str, dict] = {}
        self._pb_products: dict[str, dict] = {}
        # ── 语义层状态（阶段 1 新增；全部有默认值，不影响既有签名）────────
        #: 时钟（`timeliness.Clock`）。`None` = 懒建 `ServerClock`；单测可注入 `FakeClock`。
        self._clock = None
        #: 最近一次取数的来源/耗时/时刻（排查用，见 `Client.last_call`）。
        self._last_call: dict = {}
        #: 交易日历缓存（只缓存"上一交易日"，同一天只取一次）。
        self._cal: dict = {}
        #: 交易日历（PROD-002）。懒取数：首次调用才发请求；
        #: `clock_probe=False` 时同样零请求（硬约束与探针一致）。
        self.calendar = TradeCalendar(self)
        #: 证券主数据（PROD-001）。懒取数：snapshot 首次调用才发请求。
        self.master = SecMaster(self)
        #: 宏观 typed 层（PROD-003）。纯产品层封装：每次调用都真取数（无缓存）。见 `sections/macro.py`。
        self.macro = _Macro(self)
        #: 用户是否允许为取时刻/交易日发"便宜的探针"（`__init__` 的 `clock_probe`）。
        self._clock_probe = bool(clock_probe)
        #: 实际是否允许探针。⚠️ 只有跑过 `__init__` 的 Client 才有；
        #: 测试里用 `Client.__new__` 造的裸对象（不建连）读不到 → 直接当 False，
        #: 绝不能因为补 meta 而真去联网。
        self._probe_allowed = self._clock_probe
        self._in_cal = False              # 防"取上一交易日"递归重入
        #: 两义代码（`000001`/`000300`/`000852`/`000016`）是否**升级成异常**。
        #:
        #: 默认 `False` = 只 `warnings.warn` 提醒、照旧解析（"两义"不等于"错"：
        #: `000001` 确实是平安银行）。批处理/入库这类要确定性的场景传 `True`，
        #: 拿不到确定答案就 `errors.AmbiguousSymbol` 炸掉，而不是生成一批错口径的数据。
        self._strict_symbols = bool(strict_symbols)
        self._load_products()









































































    # ── 能力边界（阶段 6）────────────────────────────────────────────────
    def capabilities(self, *, instrument: str | None = None,
                     available_only: bool = False) -> Table:
        """**能力边界表**：哪个品种的哪种能力拿得到、拿不到、为什么、怎么绕。

        它回答的是"这个库到底能干什么"，而不是"现在数据是多少"。所以：

        * **一个请求都不发**（静态注册表，见 `tdxdata/capabilities.py`）——
          也**不会**覆盖 `Client.last_call`，因为它不是一次取数；
        * `provenance.as_of` 恒为 `None` 且**必带**说明 note："这是代码里的注册表，
          不来自行情，所以没有数据日期这个概念"（不是"取不到数据日期"）；
        * `provenance.status` 是 `provisional`：它是一份**会被实证推翻**的声明，
          不享受 `final` 那种"定稿"待遇。

        参数
        ----
        instrument : str | None
            品种代码过滤，取值见 `tdxdata.capabilities.INSTRUMENTS`
            （`a_share` / `bj` / `index` / `board` / `etf` / `bond` / `hk` /
            `futures` / `option` / `cbt` / `forex` / `all`）。大小写/空白都会规整。
        available_only : bool
            只要 `available=True` 的项。

        返回
        ----
        `Table`，列固定为
        `["instrument", "capability", "interface", "available", "reason", "evidence", "workaround"]`
        （`tdxdata.capabilities.CAPABILITY_COLS`）。

        抛错
        ----
        筛完为空 → `EmptyResult`（**不是**空表）：空表会被读成"这个品种确实没有能力"，
        而真相是"你筛的那个品种名不存在"。

        ```python
        with tdxdata.Client() as c:
            for r in c.capabilities(instrument="hk"):
                print(r["capability"], r["available"], r["reason"][:40])
        ```
        """
        from . import capabilities as _capmod

        t0 = time.monotonic()
        picked = _capmod.select(instrument=instrument,
                                available_only=available_only)
        if not picked:
            raise errors.EmptyResult(
                "capabilities(instrument=%r, available_only=%r) 筛完是空的。"
                "品种代码只接受 %s；若你要看全部就别传 instrument。"
                % (instrument, available_only,
                   " / ".join(_capmod.INSTRUMENTS)))
        rows = [{col: getattr(cap, _CAP_FIELD[col]) for col in _capmod.CAPABILITY_COLS}
                for cap in picked]
        table = Table(cols=list(_capmod.CAPABILITY_COLS), rows=rows,
                      cmd="tdxdata.capabilities", domain="能力边界")
        # 手工拼 provenance 而**不走 `_stamp_table`**：后者会调 `_record_call` → `_now()`，
        # 对一张静态表那就是白发一个请求（`_now()` 首次会做时钟探针）。
        # `clock=LOCAL` 是**如实标注**（这份时间戳确实是本机时钟），不是冒充服务器时刻。
        table.provenance = Provenance(
            fetched_at=datetime.now(), clock=ClockSource.LOCAL,
            cmd="tdxdata.capabilities",
            elapsed=round(max(0.0, time.monotonic() - t0), 4),
        )._replace_for(status=Status.PROVISIONAL.value).with_notes(
            "能力声明是**代码里的注册表**，随实证更新（例如「服务端有、本库未实现」"
            "可能变成「已实现」），所以按非定稿处理；想复核请顺着 evidence 列去看原始记录",
            "这是库内**静态注册表**，不来自任何行情通道，所以没有数据日期/时刻可言 —— "
            "as_of 恒为 None 是「没有这个概念」，不是「取不到」")
        return table

    # ── 生命周期 ──────────────────────────────────────────────────────────
    def rate_stats(self) -> dict:
        """当前限流状态（排查用）：基准/当前间隔、累计被限流次数、冷却中的服务器数。

        ⚠️ 兼容键（**恒为固定值**）：`concurrency` / `concurrency_effective` /
        `lanes`。并发特性已于 2026-10 删除（按来源 IP 配额，多开连接换不来
        多份配额，且带永久死锁 —— 见模块 docstring 的实测表），但这三个键
        继续保留在快照里，只为不破坏已有的监控/日志解析。它们的值恒为
        `1` / `1` / `[]`。

        `pacer.stats()` 的键原样透传（`base` / `current` / `max` /
        `limited_events` / `cooling_hosts` / `hosts_tracked`）。
        `hosts_tracked` 现在**恒为 0**（不再有按主机的独立槽位）。
        """
        out = dict(self._pacer.stats())
        out["concurrency"] = 1
        out["concurrency_effective"] = 1
        out["lanes"] = []
        return out

    # ── 语义层：先问再取 ──────────────────────────────────────────────────
    def timeliness(self, kind: str, **kw) -> dict:
        """**先问再取**：这条通道现在是什么时效状态？（阶段 1 新增）

        为什么要有它：`get_bars()` 返回什么，取决于"现在几点"和"今天是不是交易日"。
        与其让调用方自己拼这些判断（拼错的代价已经实测过：盘中 13,130.88 亿 vs
        收盘 14,609.58 亿，+11.3% 直接反转"60 日最低"的结论），不如**先问一句**：

        ```python
        with tdxdata.Client() as c:
            t = c.timeliness("bar_day")
            print(t["status"], t["server_time"], t["close_cutoff"])
            bars = c.get_bars("999999", count=60)
            if bars.status != "final":
                ...    # 盘中：别拿这批数下结论
        ```

        参数
        ----
        kind : str
            至少支持：`"bar_day"` / `"bar_min"` / `"minutes"` / `"ticks"` /
            `"ztqd"` / `"lrmx"` / `"north"` / `"market_stat_industry"` / `"boards"`。
            不认识的 kind **不抛错**，返回 `provisional` + `note` 说明（问一句不该炸）。
        data_date : str | date | None
            （可选，走 `**kw`）该数据集的数据日；不给就按"当日"判。

        返回
        ----
        dict：`kind` / `data_date` / `status`（`enums.Status`）/ `server_time` /
        `close_cutoff`（`"15:35"`）/ `note`，另附 `fetch_clock`（`server`|`local`）
        与 `prev_trade_date`（拿不到就是 `None`）。

        ⚠️ `Status.FINAL` 只表示**这个口径定稿了**，不表示"今天全市场成交都在里面"：
        日线口径不含盘后固定价格交易（详见 `tdxdata/timeliness.py` 模块头）。
        ⚠️ 名字**刻意不以 `get_` 开头**：它不是取数入口，没有"空结果"这种形态。
        """
        key = str(kind or "").strip().lower()
        info = self._now()
        raw_date = kw.get("data_date")
        data_date = timeliness.parse_yyyymmdd(raw_date)
        notes: list[str] = []

        if info.clock != "server":
            notes.append("时刻来自本机兜底（%s）" % (info.note or "服务器时刻不可得"))
        if raw_date is not None and data_date is None:
            notes.append("data_date=%r 解析不出日期，已按 None 处理" % (raw_date,))

        prev = None
        if key in ("ztqd", "lrmx", "north", "market_stat_industry", "boards"):
            prev = self._prev_trade_date()
            if prev is None:
                notes.append("无法确定上一交易日，时效判定已降级（不会给出 final）")

        if key == "bar_day":
            status = timeliness.judge_intraday(info, cutoff=timeliness.CLOSE_CUTOFF)
            notes.append("口径同 judge_bar 的「当日日线」分支：%s 前算 provisional"
                         % FINAL_CUTOFF_HHMM)
        elif key == "bar_min":
            status = timeliness.judge_intraday(info, cutoff=timeliness.MIN_BAR_CUTOFF)
            notes.append("分钟当根的最终口径是「该根周期结束时刻」，见 timeliness.bar_period_end")
        elif key in ("minutes",):
            status = timeliness.judge_intraday(info, cutoff=timeliness.MIN_BAR_CUTOFF)
        elif key in ("ticks", "quotes", "boards"):
            status = timeliness.judge_intraday(info, cutoff=timeliness.CLOSE_CUTOFF)
        elif key in ("ztqd", "lrmx", "north"):
            status = timeliness.judge_product(key, data_date, server_now=info,
                                              prev_trade_date=prev)
            evidence = timeliness.PRODUCT_EVIDENCE.get(key)
            if evidence and status is Status.DELAYED:
                notes.append(evidence)
        elif key in ("market_stat_industry", "industry"):
            status = timeliness.judge_market_stat("industry", data_date,
                                                  server_now=info,
                                                  prev_trade_date=prev)
            key = "market_stat_industry"
        elif key in ("updown", "sentiment"):
            status = timeliness.judge_market_stat(key, data_date, server_now=info,
                                                  prev_trade_date=prev)
        else:
            status = timeliness.judge_unregistered(server_now=info)
            notes.append("未登记的 kind=%r：%s" % (kind, timeliness.UNREGISTERED_NOTE))

        return {
            "kind": key,
            "data_date": data_date.isoformat() if data_date else None,
            "status": status,
            "server_time": info.at.isoformat(sep=" ", timespec="seconds"),
            "close_cutoff": FINAL_CUTOFF_HHMM,
            "fetch_clock": info.clock,
            "prev_trade_date": prev.isoformat() if prev else None,
            "note": "；".join(notes) if notes else "",
        }

    def close(self) -> None:
        """关闭长连接（本实例那条 + PB 路径的持久连接）。

        ⚠️ PB 路径用的是**模块级**持久连接（进程内共享），所以
        `close()` 会把这个进程的 PB 连接一并关掉 —— 同进程里别的 `Client`
        下次取数会重新握手（多付约 1.3 s）。这是已知的进程级状态耦合
        （见 `datacenter._CONN`），根治要靠 `ARCH-001` 把它变成实例。
        """
        if self._sess is not None:
            self._sess.close()
            self._sess = None
        # PB 路径用的是模块级持久连接（进程内共享），这里一并释放
        try:
            self._dc_mod.close_pb()
        except Exception as exc:                               # noqa: BLE001
            # close() 里的清理失败：不该向正在退出的调用方抛，但留 debug 轨迹。
            _logging_mod.logger.debug("close_pb failed during close (%s)",
                                      type(exc).__name__, exc_info=True)

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc) -> bool:
        self.close()
        return False

    def __repr__(self) -> str:
        return "<tdxdata.Client host=%s 产品=%d>" % (self._host or "auto",
                                                    len(self._products))


#: 默认日期超过这个天数就告警：它是写死的常量，不跟着日历走。
#: 为什么不禁用默认值：`c.get("lhb")` 不传 date 的写法在文档与用例里到处都是，
#: 一刀切会让"无参依赖日期"的产品全部不可用。折中是**告警 + 可显式设置**，
#: 让"我在查一份上个月的旧数据"这件事至少不会被静默吞掉。
_DEFAULT_DATE_MAX_AGE_DAYS = 30
_DATE_WARNED = False


def _warn_if_date_stale() -> None:
    """默认日期距今天超过 `_DEFAULT_DATE_MAX_AGE_DAYS` 天就告警一次（每进程一次）。"""
    global _DATE_WARNED
    if _DATE_WARNED:
        return
    _DATE_WARNED = True
    from datetime import date as _date
    from datetime import datetime as _dt

    raw = str(_PLACEHOLDERS.get("date") or "")
    try:
        y, m, d = (int(x) for x in raw.replace("/", "-").split("-"))
        then = _date(y, m, d)
    except (ValueError, TypeError):
        warnings.warn("默认日期 %r 不是可解析的日期，请显式传 date=" % (raw,),
                      RuntimeWarning, stacklevel=3)
        return
    age = (_date.today() - then).days
    if age > _DEFAULT_DATE_MAX_AGE_DAYS:
        warnings.warn(
            "产品参数里的 #date# 用的是**写死的默认日期 %s**（距今 %d 天）。"
            "这不是「最近交易日」—— 它不会自己往前走。请显式传 date=「YYYY-MM-DD」，"
            "或用 tdxdata.set_default_date(...) 改默认值。"
            % (_PLACEHOLDERS.get("date"), age),
            RuntimeWarning, stacklevel=3)

# ── 拆分接线（T16）：把 `tdxdata.client` 的三个函数注入 helpers 的占位名 ──
# 测试会 monkeypatch `tdxdata.client._CATALOG` / `_DATA` / `_DATE_WARNED`，
# 所以 `_catalog` / `_templates` / `_warn_if_date_stale` 的定义必须留在本模块
# （globals 就是本模块命名空间），helpers 里只留占位名、导入时覆盖。
from ._client import helpers as _helpers  # noqa: E402

_helpers._catalog = _catalog
_helpers._templates = _templates
_helpers._warn_if_date_stale = _warn_if_date_stale
