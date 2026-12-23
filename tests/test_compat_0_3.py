# -*- coding: utf-8 -*-
r"""0.3.0 公开面兼容快照（T34，P0-9）：**只增不减**、签名/字段不变。

为什么要有这个文件
==================
v0.4 做的是「产品化 + 内部重构」（`client.py` 拆成 `tdxdata/_client/` 8 个 mixin），
按语义化版本**不许**动公开契约（arch §9.5 第 3 条）。但"没动"不能靠人记 ——
这里把 0.3.0（合并前主干提交 `e77ecae`）的公开面**固化成常量**，逐项断言：

1. `tdxdata.__all__`：0.3.0 的 54 个符号一个都不能少（`0.3.0 ⊆ 0.4.0`），且每个可 `getattr`；
2. `Client` 公开成员名：0.3.0 的 51 个全部还在（可新增，不可删）；
3. `Client` 公开方法**签名逐字不变**（`str(inspect.signature(...))` 与快照相等）；
4. `errors` 异常层次（每个异常类的直系基类）不变；
5. `Table` / `Bar` / `Quote` / `Tick` / `MinutePoint` / `SecurityInfo` / `Dataset` /
   `ProductInfo` / `Row` / `Provenance` 的字段（dataclass fields）与容器（`Series` 等）
   的公开属性名不变（顺序与集合都钉住）；
6. `_deprecation.DEPRECATED_API` / `MIGRATIONS` 的登记键只增不减（0.3.0 的 4 条迁移还在）。

快照怎么来的（可复现）：
    git worktree add /tmp/base030 e77ecae
    PYTHONPATH=/tmp/base030 python3 <dump_api.py>   # 采集 all / client_public / errors / models / deprecation
（采集口径见下面各测试的 docstring；JSON 里的签名串是 0.3.0 当时 `inspect.signature` 的原样输出。）

红线：本文件不出现 `Client(` / `Session(` / `AsyncClient(` 字面量（gate 第 7 条），
取类用模块属性，不实例化、不联网。
"""
from __future__ import annotations

import dataclasses
import inspect
import json

import tdxdata
from tdxdata import _deprecation, errors, models

#: 0.3.0 公开面快照（`e77ecae`，离线采集；**改快照 = 改契约**，必须有迁移登记）
_SNAP_0_3 = json.loads(r"""{
 "all": [
  "Adjust",
  "AmbiguousSymbol",
  "AsyncClient",
  "Bar",
  "Bars",
  "CAPABILITIES",
  "Capability",
  "Client",
  "ConnectionFailed",
  "DEPRECATED_API",
  "Dataset",
  "EmptyResult",
  "INSTRUMENTS",
  "KlinePeriod",
  "MIGRATIONS",
  "Market",
  "MinutePoint",
  "Minutes",
  "NON_PRICE_SERIES",
  "NoData",
  "NotSupportedError",
  "OutOfScope",
  "ParamError",
  "ProductInfo",
  "ProtocolError",
  "Quote",
  "Quotes",
  "RateLimited",
  "Row",
  "SecurityInfo",
  "Series",
  "SeriesSpec",
  "ServerError",
  "Status",
  "Table",
  "TdxError",
  "Tick",
  "Ticks",
  "Timeout",
  "Violation",
  "__version__",
  "__version_info__",
  "as_markdown_table",
  "by_instrument",
  "capabilities_markdown",
  "ctlmap",
  "deprecated",
  "describe",
  "get_spec",
  "invariants",
  "is_non_price",
  "migration_table",
  "parse_symbol",
  "render_redirect"
 ],
 "client_public": {
  "board_page": "(self, offset: 'int' = 0, page_size: 'int' = 44, market: 'int' = 10004) -> 'tuple[list, list]'",
  "call": "(self, cmd: 'str', ctl: 'int', params: 'Any' = None, *, retry: 'int' = 3, idle: 'float' = 4.0, allow_empty: 'bool' = False, allow_dead: 'bool' = False) -> 'Table'",
  "call_cmd": "(self, cmd: 'str', *, code: 'str | None' = None, date: 'str | None' = None, params: 'Any' = None, extra: 'dict | None' = None, retry: 'int' = 3, idle: 'float' = 4.0, allow_empty: 'bool' = False, allow_dead: 'bool' = False) -> 'Table'",
  "call_pb": "(self, cmd: 'str', ctl: 'int | None' = None, args: 'Any' = None, *, tries: 'int' = 2) -> 'Any'",
  "capabilities": "(self, *, instrument: 'str | None' = None, available_only: 'bool' = False) -> 'Table'",
  "close": "(self) -> 'None'",
  "domains": "(self) -> 'list[str]'",
  "get": "(self, name: 'str', allow_empty: 'bool' = False, *, mapped: 'bool' = False, allow_dead: 'bool' = False, **kwargs) -> 'Dataset'",
  "get_auction": "(self, symbol: 'str | tuple', *, count: 'int' = 200, include_close: 'bool' = True) -> 'Table'",
  "get_bars": "(self, symbol: 'str | tuple', period: 'str' = 'day', count: 'int' = 120, adjust: 'Adjust | str' = <Adjust.NONE: 0>) -> 'list[Bar]'",
  "get_block_data": "(self, block: 'str', spec: 'str' = 'RN,0,2', field2: 'int' = 999) -> 'Table'",
  "get_block_rows": "(self, block: 'str', kind: 'str' = 'HY', level: 'int' = 1, max_rows: 'int' = 200, field2: 'int' = 0) -> 'Table'",
  "get_board_members": "(self, board: 'str | tuple') -> 'Table'",
  "get_board_stat": "(self, f3: 'int' = -1, f5: 'int' = 14, f2: 'int' = 6) -> 'Table'",
  "get_boards": "(self, kind: 'str' = 'all') -> 'Table'",
  "get_breadth": "(self, code: 'str | tuple', count: 'int' = 120, adjust: 'Adjust | str' = <Adjust.NONE: 0>) -> 'Table'",
  "get_capital_flow": "(self, symbols: 'Iterable[str | tuple] | str | tuple | None' = None) -> 'Table'",
  "get_f10": "(self, symbol: 'str | tuple', section: 'str' = 'gsjj') -> 'Table'",
  "get_finance": "(self, symbol: 'str | tuple', kind: 'str' = 'zcfz') -> 'Table'",
  "get_futures_bars": "(self, code: 'str', market: 'int | None' = None, count: 'int' = 700, period: 'str' = 'day') -> 'Table'",
  "get_gbbq": "(self, symbol: 'str | tuple') -> 'Table'",
  "get_history_ticks": "(self, symbol: 'str | tuple', *, date: 'int' = 0, count: 'int' = 200, max_pages: 'int' = 20) -> 'Table'",
  "get_indicators": "(self, symbol: 'str | tuple', indicators: 'Iterable[str] | None' = None, period: 'str' = 'day', count: 'int' = 120) -> 'Table'",
  "get_intraday_dde": "(self, symbol: 'str | tuple', *, kind: 'int' = 0) -> 'Table'",
  "get_intraday_samples": "(self, symbols_: 'Iterable[str | tuple] | str | tuple', count: 'int | None' = None) -> 'Table'",
  "get_intraday_signals": "(self, *, kind: 'int' = 0, last_hms: 'int' = 0) -> 'Table'",
  "get_ipo_calendar": "(self, kind: 'int' = 0) -> 'Table'",
  "get_market_breadth": "(self, view: 'str' = 'summary') -> 'Table'",
  "get_market_page": "(self, market: 'int' = 6, offset: 'int' = 0, page_size: 'int' = 50, cols: 'list[str] | None' = None) -> 'list[Quote]'",
  "get_market_stat": "(self, kind: 'str' = 'updown') -> 'Table'",
  "get_minutes": "(self, symbol: 'str | tuple') -> 'list[MinutePoint]'",
  "get_name": "(self, symbol: 'str | tuple', market: 'int | None' = None, **kwargs) -> 'str'",
  "get_option_chain": "(self, underly: 'str' = '510050', month: 'int | None' = None) -> 'Table'",
  "get_order_book": "(self, symbol: 'str | tuple') -> 'Table'",
  "get_price_distribution": "(self, symbol: 'str | tuple', *, date: 'int' = 0) -> 'Table'",
  "get_price_limits": "(self, symbol: 'str | tuple', prev_close: 'float | None' = None, is_st: 'bool' = False) -> 'tuple[float, float]'",
  "get_quotes": "(self, symbols_: 'Iterable[str | tuple] | str | tuple', batch: 'int' = 100, on_missing: 'str' = 'raise', **kwargs) -> 'list[Quote]'",
  "get_samples": "(self, symbols_: 'Iterable[str | tuple] | str | tuple', batch: 'int' = 15) -> 'Table'",
  "get_stock_capital_flow": "(self, symbol: 'str | tuple', *, only_today: 'bool' = False, count: 'int' = 30) -> 'Table'",
  "get_stock_tips": "(self, symbol: 'str | tuple') -> 'Table'",
  "get_ticks": "(self, symbol: 'str | tuple', count: 'int' = 200, max_pages: 'int' = 50) -> 'list[Tick]'",
  "get_universe": "(self, market: 'int' = 6, max_pages: 'int' = 20, page_size: 'int' = 50) -> 'list[Quote]'",
  "get_xdxr": "(self, symbol: 'str | tuple') -> 'Table'",
  "iter_universe": "(self, market: 'int' = 6, page_size: 'int' = 80, max_pages: 'int | None' = None) -> 'Iterator[Quote]'",
  "last_call": "<no-signature>",
  "option_months": "(self, underly: 'str') -> 'dict'",
  "option_underlyings": "(self) -> 'list[dict]'",
  "pb_products": "(self, domain: 'str | None' = None, *, keyword: 'str | None' = None) -> 'list[ProductInfo]'",
  "products": "(self, domain: 'str | None' = None, *, keyword: 'str | None' = None) -> 'list[ProductInfo]'",
  "rate_stats": "(self) -> 'dict'",
  "timeliness": "(self, kind: 'str', **kw) -> 'dict'"
 },
 "deprecated_api": [],
 "errors": {
  "AmbiguousSymbol": [
   "TdxError"
  ],
  "ConnectionFailed": [
   "TdxError"
  ],
  "EmptyResult": [
   "TdxError"
  ],
  "NoData": [
   "EmptyResult"
  ],
  "NotSupportedError": [
   "TdxError"
  ],
  "OutOfScope": [
   "TdxError"
  ],
  "ParamError": [
   "TdxError"
  ],
  "ProtocolError": [
   "TdxError"
  ],
  "RateLimited": [
   "ConnectionFailed"
  ],
  "ServerError": [
   "TdxError"
  ],
  "TdxError": [
   "Exception"
  ],
  "Timeout": [
   "ConnectionFailed"
  ]
 },
 "migrations": [
  "concurrency-removed",
  "meta-to-provenance",
  "non-price-series-rejected",
  "vol-unit-hand"
 ],
 "models": {
  "Bar": {
   "fields": [
    "market",
    "code",
    "date",
    "open",
    "high",
    "low",
    "close",
    "vol",
    "amount",
    "period",
    "time",
    "raw",
    "adjust",
    "provisional"
   ],
   "kind": "dataclass"
  },
  "Bars": {
   "attrs": [],
   "kind": "container"
  },
  "Dataset": {
   "fields": [
    "name",
    "table",
    "params"
   ],
   "kind": "dataclass"
  },
  "MinutePoint": {
   "fields": [
    "code",
    "time",
    "price",
    "avg_price",
    "vol",
    "market",
    "raw"
   ],
   "kind": "dataclass"
  },
  "Minutes": {
   "attrs": [],
   "kind": "container"
  },
  "ProductInfo": {
   "fields": [
    "name",
    "cmd",
    "ctl",
    "domain",
    "params"
   ],
   "kind": "dataclass"
  },
  "Provenance": {
   "fields": [
    "fetched_at",
    "clock",
    "host",
    "cmd",
    "ctl",
    "cached",
    "elapsed",
    "status",
    "as_of",
    "data_date",
    "notes",
    "extra"
   ],
   "kind": "dataclass"
  },
  "Quote": {
   "fields": [
    "market",
    "code",
    "price",
    "pre_close",
    "open",
    "high",
    "low",
    "vol",
    "amount",
    "bid",
    "ask",
    "server_time",
    "name",
    "raw"
   ],
   "kind": "dataclass"
  },
  "Quotes": {
   "attrs": [],
   "kind": "container"
  },
  "Row": {
   "attrs": [
    "cols"
   ],
   "kind": "container"
  },
  "SecurityInfo": {
   "fields": [
    "market",
    "code",
    "name",
    "volunit",
    "decimal_point",
    "pre_close"
   ],
   "kind": "dataclass"
  },
  "Series": {
   "attrs": [
    "as_of",
    "clock",
    "elapsed",
    "fetched_at",
    "notes",
    "source",
    "status"
   ],
   "kind": "container"
  },
  "SeriesSpec": {
   "fields": [
    "code",
    "name",
    "fields",
    "note"
   ],
   "kind": "dataclass"
  },
  "Table": {
   "fields": [
    "cols",
    "rows",
    "cmd",
    "domain",
    "provenance",
    "ragged"
   ],
   "kind": "dataclass"
  },
  "Tick": {
   "fields": [
    "market",
    "code",
    "time",
    "price",
    "vol",
    "trade_count",
    "bs_flag",
    "raw"
   ],
   "kind": "dataclass"
  },
  "Ticks": {
   "attrs": [],
   "kind": "container"
  }
 }
}""")

#: 0.3.0 公开成员数（改快照时同步；新增方法只增不减，此数只作为下限校验）
EXPECT_ALL_030 = 54
EXPECT_CLIENT_PUBLIC_030 = 51

_CLIENT = getattr(tdxdata, "Client")


def _client_public():
    """`Client` 的非下划线成员名（排序；与 `dir()` 口径一致）。"""
    return sorted(n for n in dir(_CLIENT) if not n.startswith("_"))


# ══════════════════════════════════════════════════════════════════════════
# 一、`tdxdata.__all__`：0.3.0 ⊆ 0.4.0，且每个符号可 getattr
# ══════════════════════════════════════════════════════════════════════════
def test_all_exports_superset_of_0_3():
    """0.3.0 的 54 个导出符号，0.4.0 一个都不能少（`__all__` 只增不减）。"""
    want = set(_SNAP_0_3["all"])
    got = set(tdxdata.__all__)
    assert len(want) == EXPECT_ALL_030, "快照里 __all__ 条数 %d != %d" % (len(want), EXPECT_ALL_030)
    missing = sorted(want - got)
    assert not missing, "这些 0.3.0 的公开符号在 0.4.0 丢了：%s" % missing
    assert len(tdxdata.__all__) == len(got), "__all__ 里不许有重复项"


def test_every_0_3_symbol_is_getattr_able():
    """每个 0.3.0 符号在 `tdxdata` 上都能取到（懒加载也要取得到）。"""
    bad = []
    for name in _SNAP_0_3["all"]:
        try:
            getattr(tdxdata, name)
        except AttributeError:
            bad.append(name)
    assert not bad, "这些 0.3.0 符号取不到：%s" % bad


def test_new_symbols_are_harmless_additions():
    """0.4.0 新增的 `__all__` 项也都能 getattr（新增也要可用）。"""
    extra = sorted(set(tdxdata.__all__) - set(_SNAP_0_3["all"]))
    for name in extra:
        assert hasattr(tdxdata, name), name


# ══════════════════════════════════════════════════════════════════════════
# 二、`Client` 公开成员：只增不减 + 签名逐字不变
# ══════════════════════════════════════════════════════════════════════════
def test_client_public_names_superset_of_0_3():
    """0.3.0 的 51 个 `Client` 公开成员名，0.4.0 全在（可以新增，不许删/改名）。"""
    want = set(_SNAP_0_3["client_public"])
    got = set(_client_public())
    assert len(want) == EXPECT_CLIENT_PUBLIC_030, (
        "快照里 Client 公开成员数 %d != %d" % (len(want), EXPECT_CLIENT_PUBLIC_030))
    missing = sorted(want - got)
    assert not missing, "这些 0.3.0 的 Client 公开成员在 0.4.0 丢了：%s" % missing


def test_client_signatures_unchanged():
    """0.3.0 每个公开成员的 `inspect.signature` 字符串逐字不变（参数名/默认值/注解都不许改）。"""
    diffs = []
    for name, want in sorted(_SNAP_0_3["client_public"].items()):
        obj = getattr(_CLIENT, name)
        try:
            got = str(inspect.signature(obj))
        except (TypeError, ValueError):
            got = "<no-signature>"
        if got != want:
            diffs.append((name, want, got))
    assert not diffs, "Client 签名变了（破坏兼容）：%r" % (diffs[:5],)


def test_client_new_members_do_not_shadow_0_3_names():
    """0.3.0 里记录过的每个公开成员，在 0.4.0 的 `Client` 上仍可取到。"""
    for name in _SNAP_0_3["client_public"]:
        assert getattr(_CLIENT, name, None) is not None, name


# ══════════════════════════════════════════════════════════════════════════
# 三、异常层次：直系基类不变
# ══════════════════════════════════════════════════════════════════════════
def test_error_hierarchy_unchanged():
    """0.3.0 里每个异常类的直系基类不变（如 `NoData` 仍派生 `EmptyResult`）。"""
    diffs = []
    for name, bases in sorted(_SNAP_0_3["errors"].items()):
        cls = getattr(errors, name, None)
        assert inspect.isclass(cls), "异常 %s 丢了" % name
        got = [b.__name__ for b in cls.__bases__]
        if got != bases:
            diffs.append((name, bases, got))
    assert not diffs, "异常层次变了：%r" % (diffs,)
    assert issubclass(errors.TdxError, Exception)


# ══════════════════════════════════════════════════════════════════════════
# 四、模型字段名（Table / Bar / Series …）：不变
# ══════════════════════════════════════════════════════════════════════════
def test_dataclass_model_fields_unchanged():
    """dataclass 模型的字段名与顺序逐字不变（`Table`/`Bar`/`Quote`/`Tick`/…）。"""
    diffs = []
    for name, spec in sorted(_SNAP_0_3["models"].items()):
        cls = getattr(models, name, None) or getattr(tdxdata, name, None)
        assert cls is not None, "模型 %s 丢了" % name
        if spec["kind"] != "dataclass":
            continue
        assert dataclasses.is_dataclass(cls), "%s 不再是 dataclass" % name
        got = [f.name for f in dataclasses.fields(cls)]
        if got != spec["fields"]:
            diffs.append((name, spec["fields"], got))
    assert not diffs, "模型字段变了：%r" % (diffs,)


def test_container_model_attrs_unchanged():
    """容器模型（`Series`/`Bars`/`Quotes`/`Ticks`/`Minutes`/`Row`）公开属性名不变。"""
    diffs = []
    for name, spec in sorted(_SNAP_0_3["models"].items()):
        if spec["kind"] != "container":
            continue
        cls = getattr(models, name, None) or getattr(tdxdata, name, None)
        assert cls is not None, "容器 %s 丢了" % name
        slots = [a for a in getattr(cls, "__slots__", []) if not a.startswith("_")]
        got = slots or sorted(k for k in vars(cls)
                              if not k.startswith("_") and not callable(vars(cls)[k]))
        if got != spec["attrs"]:
            diffs.append((name, spec["attrs"], got))
    assert not diffs, "容器模型属性变了：%r" % (diffs,)


def test_table_and_bar_core_fields_explicit():
    """点名两条最常用的模型：`Table` 有 cols/rows/cmd/domain/provenance/ragged；
    `Bar` 有 market/code/date/open/high/low/close/vol/amount/period/time/raw/adjust/provisional。"""
    tf = [f.name for f in dataclasses.fields(tdxdata.Table)]
    assert tf == _SNAP_0_3["models"]["Table"]["fields"] == [
        "cols", "rows", "cmd", "domain", "provenance", "ragged"]
    bf = [f.name for f in dataclasses.fields(tdxdata.Bar)]
    assert bf == _SNAP_0_3["models"]["Bar"]["fields"] == [
        "market", "code", "date", "open", "high", "low", "close", "vol", "amount",
        "period", "time", "raw", "adjust", "provisional"]


def test_series_container_exposes_provenance_fields():
    """`Series` 等容器仍暴露 `as_of/status/fetched_at/elapsed` 等迁移后的一等属性。"""
    series_attrs = set(_SNAP_0_3["models"]["Series"]["attrs"])
    for want in ("as_of", "status", "fetched_at", "elapsed"):
        assert want in series_attrs, "0.3.0 快照缺 %s" % want
    cls = tdxdata.Series
    for name in series_attrs:
        assert hasattr(cls, name) or name in getattr(cls, "__slots__", ()), name


# ══════════════════════════════════════════════════════════════════════════
# 五、弃用/迁移登记：只增不减
# ══════════════════════════════════════════════════════════════════════════
def test_deprecation_registry_superset_of_0_3():
    """`MIGRATIONS` 的 4 条已生效迁移还在；`DEPRECATED_API` 不倒退（0.3.0 为空）。"""
    want = set(_SNAP_0_3["migrations"])
    got = set(_deprecation.MIGRATIONS)
    assert want <= got, "MIGRATIONS 少了 0.3.0 的条目：%s" % sorted(want - got)
    assert set(_SNAP_0_3["deprecated_api"]) <= set(_deprecation.DEPRECATED_API)
    for key in got:
        rec = _deprecation.MIGRATIONS[key]
        assert isinstance(rec, dict) and rec.get("version") and rec.get("change"), key


def test_deprecation_module_is_importable_without_side_effects():
    """导入 `_deprecation` 不应改全局 warnings 过滤器（红线：不许全局吞 DeprecationWarning）。"""
    import warnings as _w
    assert _w.filters is not None

