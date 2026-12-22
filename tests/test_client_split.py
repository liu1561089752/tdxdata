# -*- coding: utf-8 -*-
"""阶段 D（T21）门禁：`tdxdata/client.py` 拆分成 `_client/` 私有包后**公开面不变**。

为什么这些断言必须存在
--------------------
拆分（3904 行 → 门面 + 8 个 mixin）是**纯搬家**：公开 API、私有再导出名、
`Client` 的身份（`__module__` / `__qualname__`）、裸对象 `Client.__new__` 的
用法、`dir()` 的名字集合 —— 一条都不许变。搬家最容易出的不是逻辑 bug，而是
**悄悄少了一个名字**（某个私有函数没再导出 → 只有用到它的那条边角用例会红，
甚至没用例覆盖就没人发现）。

判据（口径写死）
----------------
1. `wc -l tdxdata/client.py` ≤ 520（门面不许再长回去）；
2. `_client/` 的模块清单齐全；
3. 公开导入路径与 `Client` 身份不变；
4. `dir(Client)` 的**全部**名字与重构前快照逐个相等（含私有名）；
5. 被测试/代码引用的旧模块级私有名全部仍可从 `tdxdata.client` 取到；
6. `_client` 内不含跨 mixin import（也不反向 import `tdxdata.client`）；
7. 裸对象（`Client.__new__`）仍能跑 `_load_products()` 并拿到 525 条产品。
"""
from __future__ import annotations

import ast
import inspect
import os

import tdxdata
from tdxdata import client as client_mod

_CLS = getattr(tdxdata, "Client")

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CLIENT_PY = os.path.join(_ROOT, "tdxdata", "client.py")
_CLIENT_PKG = os.path.join(_ROOT, "tdxdata", "_client")

#: 重构前 `dir(Client)` 的**逐个**快照（112 个名字，含私有名）。
#: 这是"公开面不变"的最强判据：`dir(Client)` 是 `_aio_parity` / 文档生成 /
#: 用户 `getattr` 一起看的那个集合。
CLIENT_DIR_SNAPSHOT = sorted([
    "_FetchSpec", "__class__", "__delattr__", "__dict__", "__dir__",
    "__doc__", "__enter__", "__eq__", "__exit__", "__format__", "__ge__",
    "__getattribute__", "__getstate__", "__gt__", "__hash__", "__init__",
    "__init_subclass__", "__le__", "__lt__", "__module__", "__ne__",
    "__new__", "__reduce__", "__reduce_ex__", "__repr__", "__setattr__",
    "__sizeof__", "__str__", "__subclasshook__", "__weakref__",
    "_cache_set", "_check_cmd_prefix", "_check_quote_symbol",
    "_check_symbol", "_clock_obj", "_describe_product", "_drop_session",
    "_ensure", "_fetch", "_fetch_bars", "_filter_products",
    "_finish_series", "_finish_table", "_get_with_params", "_live_session",
    "_load_products", "_local_clock_note", "_make_table",
    "_map_independent", "_note_limited", "_now", "_pace", "_pb_host",
    "_period_str", "_prev_trade_date", "_probe_quote_time", "_prov_from",
    "_record_call", "_session_host", "_snapshot_status", "_stamp_table",
    "board_page", "call", "call_cmd", "call_pb", "capabilities", "close",
    "domains", "get", "get_auction", "get_bars", "get_block_data",
    "get_block_rows", "get_board_members", "get_board_stat", "get_boards",
    "get_breadth", "get_capital_flow", "get_f10", "get_finance",
    "get_futures_bars", "get_gbbq", "get_history_ticks", "get_indicators",
    "get_intraday_dde", "get_intraday_samples", "get_intraday_signals",
    "get_ipo_calendar", "get_market_breadth", "get_market_page",
    "get_market_stat", "get_minutes", "get_name", "get_option_chain",
    "get_order_book", "get_price_distribution", "get_price_limits",
    "get_quotes", "get_samples", "get_stock_capital_flow", "get_stock_tips",
    "get_ticks", "get_universe", "get_xdxr", "iter_universe", "last_call",
    "option_months", "option_underlyings", "pb_products", "products",
    "rate_stats", "timeliness",
])

#: 公开方法名（51 个）—— 与 `tests/test_aio_parity.py` 看的那个集合一致。
CLIENT_PUBLIC_SNAPSHOT = sorted(n for n in CLIENT_DIR_SNAPSHOT
                                if not n.startswith("_"))

#: `_client/` 的模块清单（8 个 mixin 模块 + helpers + 包标记）。
CLIENT_PKG_MODULES = sorted([
    "__init__.py", "catalog.py", "dc_api.py", "guard.py", "helpers.py",
    "market_kline.py", "market_quotes.py", "pipeline.py", "sections_api.py",
    "state.py",
])

#: 8 个 mixin（`Client` 的基类，顺序即 MRO 顺序）。
MIXINS = [
    "_DcApiMixin", "_CatalogMixin", "_GuardMixin", "_StateMixin",
    "_PipelineMixin", "_KlineMixin", "_QuotesMixin", "_SectionsMixin",
]

#: 旧 `tdxdata.client.<私有名>` 的调用点（测试 + 库内 + 文档工具）：
#: 这些名字必须仍能 `from tdxdata.client import ...` —— 靠显式再导出，不靠 `__getattr__`。
REQUIRED_PRIVATE = [
    # models / 枚举（本来就是 import 进来的名字）
    "_ADJUST_CODE", "_ADJUST_NAME", "_CAP_FIELD", "_IND_DEFAULTS",
    "_IND_DEFAULT_PARAMS", "_IND_NAMES", "_INTRADAY", "_NOT_IMPL",
    "_PERIOD_DEAD", "_PERIOD_STR", "_RESET_CODES",
    # helpers 里的纯函数（T16 搬出）
    "_adjust_code", "_bar_as_of", "_breadth_unknown_msg", "_collect_ticks",
    "_f", "_fill", "_hhmm", "_i", "_indicator_columns", "_num_or_none",
    "_parse_stamp", "_peer_reset", "_quote_from_page_row", "_quote_from_row",
    "_stamp", "_tick_from_row", "_vol_kind", "_vol_to_hand", "set_default_date",
    # 模块级状态（patch 目标不搬家，见 T21 说明）
    "_CATALOG", "_CMD_TEMPLATES", "_DATA", "_DATE_WARNED",
    "_DEFAULT_DATE_MAX_AGE_DAYS", "_DEFAULT_GAP", "_PLACEHOLDERS",
    # 目录 / 校验（T17 搬进 helpers，client 再导出）
    "_catalog", "_templates", "_catalog_total", "_cmd_params",
    "_near_cmd_hint", "_check_dead_cmd", "_check_empty_slots",
    "_check_source_params", "_DEAD_SNAPSHOT_DATE", "_NO_PARAMS",
    "_PROBE_OK_HINT", "_CHANNEL_OK_HINT", "_EMPTY_CONTAINERS",
    # 管道（T18）
    "_FetchSpec", "_NO_AS_OF_DC", "_ragged_note", "_warn_if_date_stale",
]

#: 结构性私有名：只能由 `_client/*` 内部使用，**不该**出现在 `tdxdata.client` 上。
INTERNAL_ONLY = ["_read_catalog", "_build_templates"]


# ══════════════════════════════════════════════════════════════════════════
# 一、门面不许再长回去 + `_client/` 清单
# ══════════════════════════════════════════════════════════════════════════
def test_client_facade_is_within_line_budget():
    with open(_CLIENT_PY, encoding="utf-8") as f:
        n = sum(1 for _ in f)
    assert n <= 520, "client.py 有 %d 行（门面上限 520）" % n


def test_client_package_has_all_modules():
    got = sorted(os.listdir(_CLIENT_PKG))
    got = [f for f in got if f.endswith(".py")]
    assert got == CLIENT_PKG_MODULES, got


# ══════════════════════════════════════════════════════════════════════════
# 二、公开导入路径与 `Client` 身份不变
# ══════════════════════════════════════════════════════════════════════════
def test_public_import_path_and_identity():
    from tdxdata import Client                       # 公开路径
    from tdxdata.client import Client as C2          # 旧路径

    assert Client is C2 is _CLS
    assert Client.__module__ == "tdxdata.client"
    assert Client.__qualname__ == "Client"
    assert Client.__name__ == "Client"


def test_client_inherits_the_eight_mixins_in_order():
    names = [b.__name__ for b in _CLS.__bases__]
    assert names == MIXINS, names
    import tdxdata._client.catalog
    import tdxdata._client.dc_api
    import tdxdata._client.guard
    import tdxdata._client.market_kline
    import tdxdata._client.market_quotes
    import tdxdata._client.pipeline
    import tdxdata._client.sections_api
    import tdxdata._client.state

    mods = [tdxdata._client.dc_api, tdxdata._client.catalog,
            tdxdata._client.guard, tdxdata._client.state,
            tdxdata._client.pipeline, tdxdata._client.market_kline,
            tdxdata._client.market_quotes, tdxdata._client.sections_api]
    for mixin, mod in zip(MIXINS, mods):
        assert hasattr(mod, mixin), (mixin, mod.__name__)


def test_init_signature_is_unchanged():
    params = list(inspect.signature(_CLS.__init__).parameters)
    assert params == ["self", "host", "timeout", "gap", "cache",
                      "clock_probe", "strict_symbols"], params


# ══════════════════════════════════════════════════════════════════════════
# 三、`dir(Client)` 与重构前快照逐个相等
# ══════════════════════════════════════════════════════════════════════════
#: `object.__getstate__` 在 3.11+ 才存在，快照是在 3.11+ 采的，故从期望集合里剔除
#: 以兼容 3.10。其它解释器版本相关的 dunder（如 3.13+ 的 `__firstlineno__` /
#: `__static_attributes__`）由下方的「只比快照内 dunder」规则统一忽略。
VERSION_DEPENDENT_DUNDERS = {"__getstate__"}


def _is_dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


def test_dir_client_matches_pre_split_snapshot():
    expected = sorted(n for n in CLIENT_DIR_SNAPSHOT
                      if n not in VERSION_DEPENDENT_DUNDERS)
    expected_set = set(expected)
    # 非 dunder 名字必须与快照逐个相等；dunder 只校验快照里列出的那些，
    # 这样新 CPython 版本自动加到类上的 dunder 不会破坏断言。
    actual = sorted(n for n in dir(_CLS)
                    if not _is_dunder(n) or n in expected_set)
    assert actual == expected


def test_public_method_names_match_pre_split_snapshot():
    pub = sorted(n for n in dir(_CLS) if not n.startswith("_"))
    assert pub == CLIENT_PUBLIC_SNAPSHOT
    assert len(pub) == 51


def test_every_public_method_has_a_docstring():
    missing = []
    for name in CLIENT_PUBLIC_SNAPSHOT:
        attr = getattr(_CLS, name, None)
        doc = getattr(attr, "__doc__", None)
        if not (isinstance(doc, str) and doc.strip()):
            missing.append(name)
    assert not missing, missing


# ══════════════════════════════════════════════════════════════════════════
# 四、旧模块级私有名全部仍可 `from tdxdata.client import ...`
# ══════════════════════════════════════════════════════════════════════════
def test_required_private_names_are_reexported():
    missing = [n for n in REQUIRED_PRIVATE if not hasattr(client_mod, n)]
    assert not missing, missing


def test_catalog_readers_live_in_the_catalog_module():
    """`_read_catalog` / `_build_templates` 的实现落在 `_client.catalog`（client 只做薄壳）。"""
    from tdxdata._client import catalog as catalog_mod

    for name in INTERNAL_ONLY:
        assert hasattr(catalog_mod, name), name


def test_reexport_is_explicit_not_getattr():
    """`client.py` 不许用模块级 `__getattr__` 兜底：显式再导出才查得到来源。"""
    tree = ast.parse(open(_CLIENT_PY, encoding="utf-8").read())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            assert node.name not in ("__getattr__", "__dir__"), node.name


# ══════════════════════════════════════════════════════════════════════════
# 五、`_client/*` 的依赖方向（mixin 之间不互相 import，也不反向 import client）
# ══════════════════════════════════════════════════════════════════════════
def _imports(path):
    """文件里所有 import 的 (level, module)（含函数体内的懒 import）。"""
    tree = ast.parse(open(path, encoding="utf-8").read())
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            out.append((node.level, node.module or "", node.lineno))
        elif isinstance(node, ast.Import):
            for a in node.names:
                out.append((0, a.name, node.lineno))
    return out


def test_no_reverse_import_of_client():
    """`_client/*` 一律不许 import `tdxdata.client`（会成环）。"""
    bad = []
    for fname in CLIENT_PKG_MODULES:
        path = os.path.join(_CLIENT_PKG, fname)
        for level, mod, lineno in _imports(path):
            if mod in ("client", "tdxdata.client") or mod.endswith(".client"):
                bad.append((fname, lineno, mod))
    assert not bad, bad


def test_mixins_do_not_import_each_other():
    """mixin 模块之间不互相 import：跨 mixin 的调用走 `self.`，纯函数走 `helpers`。"""
    bad = []
    for fname in CLIENT_PKG_MODULES:
        if fname in ("__init__.py", "helpers.py"):
            continue
        for level, mod, lineno in _imports(os.path.join(_CLIENT_PKG, fname)):
            if level == 1 and mod in ("",):
                continue
            if level == 1 and mod.split(".")[0] in (
                    "catalog", "dc_api", "guard", "helpers", "market_kline",
                    "market_quotes", "pipeline", "sections_api", "state"):
                # `helpers` 是纯函数模块（不是 mixin），允许；其余 mixin 不许。
                if mod.split(".")[0] != "helpers":
                    bad.append((fname, lineno, mod))
    assert not bad, bad


# ══════════════════════════════════════════════════════════════════════════
# 六、裸对象与 patch 目标
# ══════════════════════════════════════════════════════════════════════════
def test_bare_client_new_still_loads_products(monkeypatch):
    c = _CLS.__new__(_CLS)
    c._products = {}
    c._pb_products = {}
    c._load_products()
    assert len(c._products) == 525
    assert len(c._pb_products) == 50


def test_catalog_patch_targets_live_in_client_namespace(monkeypatch):
    """`_CATALOG` / `_DATA` 是测试 patch 的名字：`_catalog()` 必须读 client 的那份。"""
    monkeypatch.setattr(client_mod, "_CATALOG", {})
    cat = client_mod._catalog()
    assert cat is client_mod._CATALOG
    assert len(cat["products"]) == 525

    monkeypatch.setattr(client_mod, "_DATA", "/nonexistent/products.json")
    monkeypatch.setattr(client_mod, "_CATALOG", {})
    try:
        client_mod._catalog()
    except Exception as exc:                        # noqa: BLE001
        assert "products.json" in str(exc)
    else:                                            # pragma: no cover
        raise AssertionError("_catalog() 没有读 client 命名空间的 _DATA")


def test_templates_patch_target_lives_in_client_namespace(monkeypatch):
    monkeypatch.setattr(client_mod, "_CMD_TEMPLATES", {})
    got = client_mod._templates()
    assert got is client_mod._CMD_TEMPLATES
    assert got, "模板索引不该为空"


# ══════════════════════════════════════════════════════════════════════════
# 七、依赖体检脚本（tools/check_imports.py）自己也得是绿的
# ══════════════════════════════════════════════════════════════════════════
def test_check_imports_script_reports_zero_violations():
    """`tools/check_imports.py`（T22）跑在本仓库上必须 0 违规、退出码 0。"""
    import subprocess
    import sys

    script = os.path.join(_ROOT, "tools", "check_imports.py")
    proc = subprocess.run([sys.executable, script], capture_output=True,
                          text=True, cwd=_ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "违规 0 条" in proc.stdout, proc.stdout


def test_every_function_in_client_package_has_a_docstring():
    """`_client/*.py` 里的函数/类（含 mixin 方法）必须逐个带 docstring（T22 判据）。"""
    missing = []
    for fname in CLIENT_PKG_MODULES:
        path = os.path.join(_CLIENT_PKG, fname)
        tree = ast.parse(open(path, encoding="utf-8").read(), filename=path)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                if not ast.get_docstring(node):
                    missing.append("%s:%s" % (fname, node.name))
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    if isinstance(sub, ast.FunctionDef) \
                            and not ast.get_docstring(sub):
                        missing.append("%s:%s.%s" % (fname, node.name, sub.name))
    assert not missing, missing


# ══════════════════════════════════════════════════════════════════════════
# 八、import 期不读任何目录数据（性能：架构 §5.2-4 的守卫）
# ══════════════════════════════════════════════════════════════════════════
def test_import_does_not_load_catalog_data():
    """`import tdxdata` 只加载代码：产品表 / 命令目录都必须**还没读**。"""
    import subprocess
    import sys

    lines = [
        "import tdxdata, tdxdata.client as C",
        "from tdxdata._engine import ctlmap",
        "assert C._CATALOG == {}, 'import 期就读了 products.json'",
        "assert C._CMD_TEMPLATES == {}, 'import 期就建了模板索引'",
        "assert ctlmap._cache is None, 'import 期就读了 ctl_map.json'",
        "print('OK')",
    ]
    code = chr(10).join(lines)
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, cwd=_ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OK" in proc.stdout


# ══════════════════════════════════════════════════════════════════════════
# 九、PEP 562 懒导出（性能补救）：`import tdxdata` 不拖 client，但属性访问照旧
# ══════════════════════════════════════════════════════════════════════════
def test_lazy_export_client_and_capabilities_still_work():
    """`import tdxdata` 不再加载 `tdxdata.client`；`tdxdata.Client` / `from tdxdata import Client`
    首次访问才导入且结果正确（与既有 `AsyncClient` 同一套 `__getattr__` 机制）。"""
    import subprocess
    import sys

    lines = [
        "import sys, tdxdata",
        "assert 'tdxdata.client' not in sys.modules, 'import 期就把 client 拖进来了'",
        "assert 'tdxdata.capabilities' not in sys.modules, 'capabilities 也应懒加载'",
        "c = tdxdata.Client",
        "assert c.__module__ == 'tdxdata.client' and c.__name__ == 'Client'",
        "assert 'tdxdata.client' in sys.modules",
        "assert tdxdata.client.Client is c",
        "assert callable(tdxdata.set_default_date)",
        "assert len(tdxdata.CAPABILITIES) > 0 and tdxdata.capabilities_markdown()",
        "assert tdxdata.invariants.validate is not None and tdxdata.Violation is not None",
        "from tdxdata import Client as C2, CAPABILITIES, invariants",
        "assert C2 is c and CAPABILITIES is tdxdata.CAPABILITIES",
        "print('OK')",
    ]
    code = chr(10).join(lines)
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, cwd=_ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OK" in proc.stdout
