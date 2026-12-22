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
             _PipelineMixin):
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
        from ._engine import hq_pb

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
        from ._engine import hq_pb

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
        from ._core import check_on_missing, resolve_missing
        from ._engine import hq_extra as _x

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
        from ._engine import hq_extra as _x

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
        from ._engine import hq_extra as _x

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
        from ._engine import hq_extra as _x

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
        from ._engine import hq_extra as _x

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
        from ._engine import hq_pb as _pb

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
        from ._engine import hq_extra as _x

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
        from ._engine import hq_extra as _x
        return _x.option_underlyings()

    def option_months(self, underly: str) -> dict:
        """某标的的期权月份（`PBQQMonth`）→ `{"count","months","expires"}`。

        `months` 是 `YYYYMM` 整数（`2611` = 2026 年 11 月），
        `expires` 是 `YYYYMMDD` 到期日，两者一一对应。
        """
        from ._engine import hq_extra as _x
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
        from ._engine import hq_extra as _x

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
        from ._engine import hq_classic as classic
        from .symbols import parse_quote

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
        from ._engine import hq_extra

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
        from ._engine import hq_pb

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
        from . import indicator as _ind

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
        from . import limits as _limits

        _mkt, code = self._check_symbol(symbol)
        if prev_close is None:
            bars = self.get_bars(symbol, period="day", count=10)
            prev_close = bars[-1].close
        return _limits.price_limits(prev_close, code, is_st=is_st)

    # ── 财务 / F10 / 分红（B 组，契约见 API设计.md §2.7）──────────────────
    def get_finance(self, symbol: str | tuple, kind: str = "zcfz") -> Table:
        """财务报表（资产负债表 / 利润表 / 现金流量表 / 主要指标…）。

        标准字段名见 `tdxdata/sections/mapping.py`，原始列在每行 `raw` 里。
        `kind` 不认识会抛 `ValueError` 并列出全部合法取值。
        """
        from .sections import finance as _finance

        self._check_symbol(symbol)          # 位数/期货/两义：进网络之前就拦
        return _finance.get_finance(self, symbol, kind=kind)

    def get_f10(self, symbol: str | tuple, section: str = "gsjj") -> Table:
        """F10 个股资料（公司简介 / 经营分析 / 股东 / 分红…）。"""
        from .sections import f10 as _f10

        self._check_symbol(symbol)          # 位数/期货/两义：进网络之前就拦
        return _f10.get_f10(self, symbol, section=section)

    def get_xdxr(self, symbol: str | tuple) -> Table:
        """分红融资（`ph_agf10_fhrz`）。手机版 7615 无独立除权除息命令。"""
        from .sections import xdxr as _xdxr

        self._check_symbol(symbol)          # 位数/期货/两义：进网络之前就拦
        return _xdxr.get_xdxr(self, symbol)

    # ── 板块 / 资金 / 市场（C 组）────────────────────────────────────────
    def get_boards(self, kind: str = "all") -> Table:
        """板块列表。`kind`：all / industry / concept / area / index。"""
        from .sections import boards as _boards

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
        from ._engine import hq_pb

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
        from .sections import boards as _boards

        return _boards.get_board_members(self, board)

    def get_capital_flow(self, symbols: Iterable[str | tuple] | str | tuple | None = None) -> Table:
        """资金流向。`symbols=None` 取全市场排行，也可给单代码或代码列表。"""
        from .sections import flow as _flow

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
        from ._engine import hq_pb as _pb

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
        from .sections import flow as _flow

        return _flow.get_market_stat(self, kind=kind)

    def get_price_distribution(self, symbol: str | tuple, *,
                               date: int = 0) -> Table:
        """**分价表**（`HQServ.PBFJB`，ctl `0x0E`）：按价格档位汇总成交量/主动买/主动卖。

        `price` 单位为元（协议原值÷1000），`vol`/`buy_vol`/`sell_vol` 单位为手。
        """
        from .sections import pb_channels as _pbc

        return _pbc.get_price_distribution(self, symbol, date=date)

    def get_gbbq(self, symbol: str | tuple) -> Table:
        """**股本变迁 / 真实除权除息**（`HQServ.PBGbbq`，ctl `0x0F`）。

        相比 `get_xdxr()`（仅分红融资累计统计），本方法返回逐次除权除息（`category=1`：
        每10股派现/送转/配股）与股本变动（`category!=1`：前后流通/总股本，万股）历史记录。
        """
        from .sections import pb_channels as _pbc

        return _pbc.get_gbbq(self, symbol)

    def get_auction(self, symbol: str | tuple, *, count: int = 200,
                    include_close: bool = True) -> Table:
        """**集合竞价逐秒试撮序列**（`HQServ.PBAuction`，ctl `0x12`）。

        返回 `time`（`HH:MM:SS`）、`second`、`price`（元）、`vol`、`leave_qty`。
        """
        from .sections import pb_channels as _pbc

        return _pbc.get_auction(self, symbol, count=count, include_close=include_close)

    def get_ipo_calendar(self, kind: int = 0) -> Table:
        """**新股申购日历**（`HQServ.PBXgsg`，ctl `0x0F`）：`kind=0` A 股、`1` 港股。"""
        from .sections import pb_channels as _pbc

        return _pbc.get_ipo_calendar(self, kind=kind)

    def get_stock_capital_flow(self, symbol: str | tuple, *,
                               only_today: bool = False,
                               count: int = 30) -> Table:
        """**单只个股历史/当日资金流向**（`HQServ.PBONEZJLX`，ctl `0x12`）。

        返回逐日 `date`、`vol_sum`（手）、`amount_sum`（元）、`trade_count`（成交笔数），
        原始分档数组（`Vol`/`Amo`/`VolNum`）原样保留在 `row["raw"]`。
        """
        from .sections import pb_channels as _pbc

        return _pbc.get_stock_capital_flow(
            self, symbol, only_today=only_today, count=count)

    def get_order_book(self, symbol: str | tuple) -> Table:
        """**五档买卖盘与个股详细盘口**（`HQServ.PBHQInfo`，ctl `0x11`）。

        返回单行 `Table`，包含买一~买五（`bid1`..`bid5` / `bid1_vol`..`bid5_vol`）、
        卖一~卖五（`ask1`..`ask5` / `ask1_vol`..`ask5_vol`）、内外盘、成交笔数、
        量比、换手率、均价、涨跌停价、总市值、动态/TTM 市盈率与总/流通股本；
        完整 `CwInfo` / `StatInfo` 等原样保留在 `row["raw"]`。
        """
        from .sections import pb_channels as _pbc

        return _pbc.get_order_book(self, symbol)

    def get_history_ticks(self, symbol: str | tuple, *, date: int = 0,
                          count: int = 200, max_pages: int = 20) -> Table:
        """**历史 / 当日逐笔成交**（`HQServ.PBEXTick`，ctl `0x11`）。

        支持传入 `date=YYYYMMDD`（默认 `0` 为最近交易日）按日期回溯逐笔明细，
        自动向前翻页去重并按时间升序排列（`date`/`time`/`second`/`price`/`vol`，
        未锚定扩展字段留在 `row["raw"]`）。
        """
        from .sections import pb_channels as _pbc

        return _pbc.get_history_ticks(
            self, symbol, date=date, count=count, max_pages=max_pages)

    def get_intraday_dde(self, symbol: str | tuple, *, kind: int = 0) -> Table:
        """**个股分时 DDE 累计成交额与分档统计**（`HQServ.PBZSTDDE`，ctl `0x11`）。

        返回逐分钟 `minute_index`、`code` 与 `value`（累计成交额，元），
        4 组未定分档数组（`Rate`）原样保留在 `row["raw"]["rates"]`。
        """
        from .sections import pb_channels as _pbc

        return _pbc.get_intraday_dde(self, symbol, kind=kind)

    def get_stock_tips(self, symbol: str | tuple) -> Table:
        """**个股重要提示 / 分红除权预告**（`HQServ.PBTipinfo`，ctl `0x12`）。"""
        from .sections import pb_channels as _pbc

        return _pbc.get_stock_tips(self, symbol)

    def get_intraday_signals(self, *, kind: int = 0, last_hms: int = 0) -> Table:
        """**盘中异动与板块信号流**（`HQServ.PBPzxh`，ctl `0x0F`）。

        返回触发 `date`、`time`、`signal_type`、`signal_desc`、`sector`、`value`、
        首只关联标的 `code1`/`name1`/`market1`（完整多关联标的留在 `row["raw"]`）。
        """
        from .sections import pb_channels as _pbc

        return _pbc.get_intraday_signals(self, kind=kind, last_hms=last_hms)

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
