# -*- coding: utf-8 -*-
"""tdxdata —— 通达信手机版（7615）数据客户端库。

首个面向「手机版 7615」的完整 Python 库：一条 TCP 通道同时取到
**行情**（K 线 / 分时）与**数据中心**（龙虎榜 / 两融北向 / 财报 / 宏观 / 市场统计…）。

特点
----
* **纯标准库**：只用 `socket` / `struct` / `zlib` / `json`，零第三方依赖
* **同步 API**：`with Client() as c: c.get_bars(...)`，无 asyncio 学习成本
* **525 个数据产品**：按名字取数（`c.get("lhb", date=...)`），不必记命令名和 ctl
* **类型化返回**：`Bar` / `MinutePoint` / `Table` 等 dataclass，可 IDE 补全
* **错误分级**：`ParamError` / `ServerError` / `NotSupportedError` / `EmptyResult`
  —— 明确区分「参数错」「通道不通」「当期无数据」

快速开始
--------
    import tdxdata

    with tdxdata.Client() as c:
        # ① 行情
        bars = c.get_bars("600519", period="day", count=5)
        for b in bars:
            print(b.date, b.open, b.close)

        # ② 数据中心产品（525 个）
        t = c.get("lhb", date="2026-10-23")
        print(t.shape, t.cols[:5])

        # ③ 任意命令（文档里的 cmd + ctl + 参数照抄）
        cols, rows = c.call("CWServ.ph_datacenter_hg_holiday", 0x21,
                            ["001", "1"]).shape

能力边界（**重要，别当成 pytdxdata 用**）
----------------------------------------
| 能力 | 本库 | 说明 |
|---|---|---|
| K 线（1/5/15/30/60 分、日、周） | ✅ | `PBFXT`，单页 416 条 |
| 当日分时 240 点 | ✅ | `PBZST` |
| 龙虎榜 / 两融 / 北向 / 财报 / 宏观 / 市场统计 / F10 / 新股 / 大宗 | ✅ | 525 个产品 |
| 五档盘口（按代码） | ❌ | **协议层无 bid/ask 字段**，且 `PBMultiHQ` 无代码位（2026-10-25 解构）；行情列表用 `get_market_page` |
| 逐笔成交 | ✅ | `HQServ:PBTickEx`（ctl=0x11，2026-10-27 打通，自动翻页） |
| **复权 K 线** | ✅ | **`PBFXT` 的 `field8` 即复权开关**（2026-10-25 实测）：`Adjust.QFQ`=前复权、`Adjust.HFQ`=后复权，服务端算 |
| 证券代码表 / 板块成分 | ⚠️ 部分 | `get_universe` 只枚举「行情列表」；无完整代码表命令 |
"""
#: ⚠️ `Client` / `set_default_date` **不再在 import 期绑定**（性能，见 `docs/PERF.md`）：
#: 它们由文件末尾的 `__getattr__` 懒导入（PEP 562，与 `AsyncClient` 同一套机制）。
#: 效果：`import tdxdata` 只加载 models/enums/ctlmap 等轻模块；首次访问 `tdxdata.Client`
#: 时才 import `tdxdata.client`（`from tdxdata import Client` / `tdxdata.Client` 行为完全不变）。
from .enums import Adjust, KlinePeriod, Market, Status
from .errors import (
    AmbiguousSymbol,
    ConnectionFailed,
    EmptyResult,
    NoData,
    NotSupportedError,
    OutOfScope,
    ParamError,
    ProtocolError,
    RateLimited,
    ServerError,
    TdxError,
    Timeout,
)
from .models import (
    Bar,
    Bars,
    Dataset,
    Minutes,
    MinutePoint,
    ProductInfo,
    Quote,
    Quotes,
    Row,
    SecurityInfo,
    Series,
    Table,
    Tick,
    Ticks,
)
from .symbols import parse as parse_symbol
from .series_kinds import (
    NON_PRICE_SERIES,
    SeriesSpec,
    as_markdown_table,
    get_spec,
    is_non_price,
    render_redirect,
)
#: 能力边界注册表（阶段 6）。⚠️ 它自己的渲染函数在这里叫 `capabilities_markdown` ——
#: 因为 `tdxdata.as_markdown_table` **已经**是 `series_kinds` 那个，包级命名空间是
#: 已发布的契约，不许为了新模块改老导出的含义。模块内的名字仍是 `as_markdown_table`。
# (lazy: capabilities 走末尾 __getattr__)

#: 命令目录查表层（802 条：`ctl` / 请求体形态 / 参数模板 / 三档状态）。
#: **真实 import**（不是 `__getattr__` 懒加载）：`import tdxdata` 后
#: `sys.modules` 里就必须有 `tdxdata._engine.ctlmap`，否则"目录真的被加载了"
#: 这件事无从验证（`tests/test_core.py::test_public_exports_complete` 会逐项 getattr）。
from ._engine import ctlmap

#: 缓存（2026-10-29 公开）：`Client(cache="auto")` 按实测新鲜度逐命令定 TTL；
#: 也可以自带 `TTLCache(ttl=300)`。`ttl_for_cmd("hg_gdp")` 能直接查某个产品的缓存时长。
from .caching import POLICY as CACHE_POLICY
from .caching import TTLCache, auto_cache, default_ttl, ttl_for_cmd

#: 恒等式运行时闸门（批次 E，报告 §6.5）：`invariants.validate(container)`
#: 显式调用入口。闸门不自动开（性能取舍），详见 `tdxdata/invariants.py` 模块文档。
# (lazy: invariants 走末尾 __getattr__)

#: `__getattr__` 能懒解析的名字（`__dir__` 共用同一份清单 —— 分开写必有一边漏）。
#: 三组：client 入口 / 能力边界注册表 / 恒等式闸门。子模块名（`client` /
#: `capabilities` / `invariants`）也算属性：0.3.0 里 `tdxdata.capabilities` 可直接访问。
_LAZY_CLIENT = ("Client", "set_default_date", "client")
_LAZY_CAPABILITIES = ("CAPABILITIES", "INSTRUMENTS", "Capability", "by_instrument",
                      "describe", "capabilities_markdown", "capabilities")
_LAZY_INVARIANTS = ("invariants", "Violation")
_LAZY_EXPORTS = ("AsyncClient",) + _LAZY_CLIENT + _LAZY_CAPABILITIES + _LAZY_INVARIANTS


def __getattr__(name):
    """PEP 562 懒导入：`import tdxdata` 不必拖进 asyncio / `client` 这两块重模块。

    · `AsyncClient` → `tdxdata.aio`（asyncio 只在真用异步时才加载）；
    · `Client` / `set_default_date` / `client` 子模块 → `tdxdata.client`
      （v0.4 性能：拆包后 `client` 连同 8 个 mixin 约 30ms import 成本，推迟到首次访问；
      访问一次后写回模块 `__dict__`，之后是普通属性查找）；
    · `CAPABILITIES` / `Capability` / `capabilities` 子模块等 → `tdxdata.capabilities`；
    · `invariants` 子模块 / `Violation` → `tdxdata.invariants`。

    ⚠️ 子模块一律用 `importlib.import_module(".x", __name__)` 取，**不能**写
    `from . import x`：后者在包属性缺失时会走 `_handle_fromlist` 再触发本函数 → 无限递归。
    命中后写回 `globals()`（含 `AsyncClient`）：只 import 一次，之后是真属性。
    """
    if name == "AsyncClient":
        from .aio import AsyncClient as _AC

        globals()[name] = _AC
        return _AC
    if name in _LAZY_CLIENT:
        import importlib

        mod = importlib.import_module(".client", __name__)
        val = mod if name == "client" else getattr(mod, name)
        globals()[name] = val
        return val
    if name in _LAZY_CAPABILITIES:
        import importlib

        mod = importlib.import_module(".capabilities", __name__)
        if name == "capabilities":
            val = mod
        elif name == "capabilities_markdown":
            val = mod.as_markdown_table
        else:
            val = getattr(mod, name)
        globals()[name] = val
        return val
    if name in _LAZY_INVARIANTS:
        import importlib

        mod = importlib.import_module(".invariants", __name__)
        val = mod if name == "invariants" else getattr(mod, name)
        globals()[name] = val
        return val
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


def __dir__():
    """`dir(tdxdata)` 必须看得到懒导出名（PEP 562 只加 `__getattr__` 会漏）。

    返回 `globals()` 键 ∪ `__all__` ∪ 懒导出清单 —— 与 `__getattr__` 同一份清单，
    不另造第二张表。
    """
    return sorted(set(globals()) | set(__all__) | set(_LAZY_EXPORTS))


# ENG-007 版本单源：不在 __init__ 里写死，从 _version.py 读
# （pyproject 的 dynamic version 也指向同一处 —— 双路读数必然一致）。
from ._version import __version__, __version_info__

# ENG-008 弃用与迁移机制：`deprecated()` 装饰器 + 已生效变更的迁移表（单一事实源）
from ._deprecation import DEPRECATED_API, MIGRATIONS, deprecated
from ._deprecation import as_markdown_table as migration_table

__all__ = [
    # 入口
    "Client", "AsyncClient",
    # 枚举
    "Market", "KlinePeriod", "Adjust", "Status",
    # 模型
    "Bar", "MinutePoint", "Quote", "Tick", "SecurityInfo",
    "Table", "Row", "Dataset", "ProductInfo",
    # 容器（list 子类，带 meta：as_of / status / fetched_at / source / elapsed）
    "Series", "Bars", "Quotes", "Ticks", "Minutes",
    # 非价格序列登记表（880005 等：OHLC 不是价格 → get_bars 拒绝，get_breadth 给命名字段）
    "SeriesSpec", "NON_PRICE_SERIES", "get_spec", "is_non_price",
    "as_markdown_table", "render_redirect",
    # 能力边界注册表（阶段 6）：品种 × 接口 × 有无 × 依据 × 绕法
    "Capability", "CAPABILITIES", "INSTRUMENTS", "by_instrument", "describe",
    "capabilities_markdown",
    # 异常
    "TdxError", "ConnectionFailed", "Timeout", "RateLimited", "ProtocolError",
    "ParamError", "ServerError", "NotSupportedError", "EmptyResult", "NoData",
    # 标的范围（阶段 3）：品种不在覆盖范围 / 两义代码（严格模式）
    "OutOfScope", "AmbiguousSymbol",
    # 工具
    "parse_symbol",
    # 恒等式运行时闸门（批次 E）：invariants 模块 + Violation 类型
    "invariants", "Violation",
    # 命令目录查表层（`Client.call_cmd` 的单一真相）：802 条 ctl / 形态 / 参数模板 / 三档
    "ctlmap",
    # 弃用与迁移（ENG-008）：装饰器 + 已生效变更的迁移表（CHANGELOG/README 的单一事实源）
    "deprecated", "MIGRATIONS", "DEPRECATED_API", "migration_table",
    "__version__", "__version_info__",
]
