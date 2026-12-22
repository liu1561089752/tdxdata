# -*- coding: utf-8 -*-
r"""`tdxdata/_client/` 的**依赖方向体检**（纯 ast，不 import 被测代码）。

为什么要有这个脚本
------------------
`client.py` 门面（v0.4 阶段 D）把 `Client` 拆成 8 个 mixin + `helpers`，全部 import
发生在 `tdxdata/client.py` 一个点上：

    helpers ← 各 mixin ← client.py（组 `Client`）

这条链只能单向。一旦哪个 mixin 反过来 import `tdxdata.client`，就会成**环**
（`client` 在模块级 import mixin，mixin 又在模块级 import `client`）——
表现为 `ImportError: cannot import name … (most likely due to a circular import)`，
或者更坏：`client` 半初始化时被别处先 import，拿到半个模块。**mixin 之间互相
import** 同样要禁：它们在运行时经 `Client` 的 MRO 解析到同一个 `self`，
模块级互相 import 会把"谁先加载"变成一个必须小心维持的隐式约束。

判据（口径写死，机械可复核）
----------------------------
1. `_client/*.py` 里**不许**出现指向 `tdxdata.client` 的 import（含相对 `..client`
   与 `from .. import client`）——反向依赖 = 成环；
2. `_client/*.py` 里**不许** import 兄弟模块（`from . <sibling> import …`），
   唯一例外是 `helpers`（纯函数模块，不是 mixin）；
3. `helpers.py` 连 `helpers` 之外的兄弟也不许 import（它是依赖树的叶子）；
4. `__init__.py` 只做包标记，**不许 import 任何东西**（import 顺序由 `client.py`
   单点决定，不靠包初始化的副作用）；
5. 把 `client.py` 也纳入图做一次环检测：**0 个环**。

用法
----
    python tools/check_imports.py              # 默认：只报违规 + 汇总行
    python tools/check_imports.py --verbose    # 逐条打印 import 边
    python tools/check_imports.py --list       # 只列 5 条判据

退出码：0 = 0 违规；1 = 有违规（每条列出 文件:行号 → 原因）。
"""
from __future__ import annotations

import argparse
import ast
import os

_HERE = os.path.dirname(os.path.abspath(__file__))


def _resolve_root() -> str:
    """以本文件位置定位仓库根（`tools/check_imports.py` 的上一级）。"""
    env = os.environ.get("TDXDATA_ROOT")
    if env and os.path.isdir(os.path.join(env, "tdxdata")):
        return env
    return os.path.dirname(_HERE)


ROOT = _resolve_root()
PKG_DIR = os.path.join(ROOT, "tdxdata")
CLIENT_DIR = os.path.join(PKG_DIR, "_client")

#: 只做包标记的模块（它的 import 会打乱"单点决定顺序"的约定）。
INIT_MODULE = "__init__.py"
#: 依赖树的叶子：纯函数/常量模块，**谁都可以 import 它**，它不 import 兄弟。
HELPERS_MODULE = "helpers.py"

RULES = [
    "R1 `_client/*` 不得 import `tdxdata.client`（反向依赖 = 成环）",
    "R2 mixin 模块之间不得互相 import（只许 import `helpers`）",
    "R3 `helpers.py` 不得 import 任何兄弟模块（它是叶子）",
    "R4 `__init__.py` 不得 import 任何东西（import 顺序由 client.py 单点决定）",
    "R5 以 `client.py` 为根的有向图无环（0 cycle）",
]


def _modules() -> list[str]:
    """`_client/` 下的 py 文件名（稳定排序）。"""
    return sorted(f for f in os.listdir(CLIENT_DIR) if f.endswith(".py"))


def _edges(path: str) -> list[tuple[int, int, str, tuple]]:
    """一个文件里所有 import：`[(level, lineno, module, names)]`（含函数体内懒 import）。"""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names = tuple(a.name for a in node.names)
            out.append((node.level, node.lineno, node.module or "", names))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                out.append((0, node.lineno, alias.name, (alias.name,)))
    return sorted(out, key=lambda e: (e[1], e[2]))


def _is_sibling(level: int, module: str) -> str:
    """相对 import 指向 `_client/` 里的哪个兄弟模块（空串 = 不是兄弟）。"""
    if level != 1:
        return ""
    head = module.split(".")[0] if module else ""
    return head + ".py" if head else ".py"


def check() -> tuple[list[str], dict]:
    """跑 5 条判据，返回 `(违规行列表, 统计)`。"""
    bad: list[str] = []
    stats = {"files": 0, "edges": 0, "vetoed": 0}
    mods = _modules()
    stats["files"] = len(mods)

    # 图（用于 R5）：节点 = 模块文件名，边 = import 关系
    graph: dict[str, set[str]] = {m: set() for m in mods}
    graph["client.py"] = set()

    for fname in mods:
        path = os.path.join(CLIENT_DIR, fname)
        edges = _edges(path)
        stats["edges"] += sum(len(e[3]) for e in edges)
        for level, lineno, module, names in edges:
            where = "tdxdata/_client/%s:%d" % (fname, lineno)
            target = module or ("." * level + "import " + ",".join(names))

            # R1：反向 import tdxdata.client（含 `from .. import client` 这种按名字的形式）
            hits_client = (
                module == "tdxdata.client" or module.startswith("tdxdata.client.")
                or (level >= 1 and module.split(".")[0] == "client")
                or (level == 2 and not module and "client" in names))
            if hits_client:
                bad.append("%s → %s  R1 反向 import 门面（成环）"
                           % (where, target))
                graph[fname].add("client.py")
                continue

            # R3：helpers 是叶子
            if fname == HELPERS_MODULE and level == 1:
                bad.append("%s → %s  R3 helpers 不得 import 兄弟模块"
                           % (where, target))
                continue

            # R4：__init__.py 保持空壳
            if fname == INIT_MODULE:
                bad.append("%s → %s  R4 __init__.py 不得 import"
                           % (where, target))
                continue

            # `from . import helpers as _h`（level=1、module 为空）按 names 逐个看
            targets = ([n + ".py" for n in names] if level == 1 and not module
                       else [(_is_sibling(level, module))])
            for sib in targets:
                if not sib or not sib.endswith(".py"):
                    continue
                if os.path.exists(os.path.join(CLIENT_DIR, sib)):
                    if sib != HELPERS_MODULE:
                        bad.append("%s → %s  R2 mixin 之间不得互相 import"
                                   % (where, sib))
                        graph[fname].add(sib)
                    continue
                if level == 1 and not module and sib not in (
                        INIT_MODULE, HELPERS_MODULE, fname):
                    # `from . import 某个不存在/非模块名`：不是依赖方向问题，跳过
                    continue

    # 根：client.py import 哪些 mixin（R5 图要用真实的边）
    client_py = os.path.join(PKG_DIR, "client.py")
    if os.path.exists(client_py):
        for level, lineno, module, _names in _edges(client_py):
            if level == 1 and module.startswith("_client"):
                parts = module.split(".")
                if len(parts) >= 2:
                    graph["client.py"].add(parts[1] + ".py")
                else:
                    for fname in mods:   # `from ._client import catalog, state`
                        graph["client.py"].add(fname)

    cycles = _find_cycles(graph)
    stats["vetoed"] = len(cycles)
    for cyc in cycles:
        bad.append("R5 检测到环：%s" % " → ".join(cyc))

    return bad, stats


def _find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    """DFS 找环（返回能找到的环路径，去重）。"""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in graph}
    stack: list[str] = []
    found: list[list[str]] = []

    def visit(node: str) -> None:
        color[node] = GRAY
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            if nxt not in color:
                color[nxt] = WHITE
                graph.setdefault(nxt, set())
            if color[nxt] == GRAY:
                i = stack.index(nxt)
                cyc = stack[i:] + [nxt]
                key = tuple(sorted(set(cyc)))
                if not any(tuple(sorted(set(c))) == key for c in found):
                    found.append(cyc)
            elif color[nxt] == WHITE:
                visit(nxt)
        stack.pop()
        color[node] = BLACK

    for node in sorted(graph):
        if color[node] == WHITE:
            visit(node)
    return found


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="tdxdata/_client 依赖方向体检（纯 ast，零 import）")
    parser.add_argument("--verbose", action="store_true", help="逐条打印 import 边")
    parser.add_argument("--list", action="store_true", help="只列 5 条判据")
    args = parser.parse_args(argv)

    print("=" * 100)
    print("tdxdata/_client 依赖体检　根 %s" % ROOT)
    print("=" * 100)

    if args.list:
        for rule in RULES:
            print("  · " + rule)
        return 0

    if args.verbose:
        for fname in _modules():
            for level, lineno, module, names in _edges(
                    os.path.join(CLIENT_DIR, fname)):
                print("  边 %s:%d level=%d module=%r names=%s"
                      % (fname, lineno, level, module, ",".join(names)))

    bad, stats = check()
    for line in bad:
        print("  ❌ " + line)

    ok = not bad
    print("-" * 100)
    print("%s 判据：%d 文件 / %d 条 import / 5 条规则 / 违规 %d 条 / 环 %d 个"
          % ("PASS" if ok else "FAIL", stats["files"], stats["edges"],
             len(bad), stats["vetoed"]))
    for rule in RULES:
        print("  · " + rule)

    if not ok:
        print("结论：依赖方向违规（见上），退出码 1")
        return 1
    print("结论：0 违规 —— 依赖方向单向（helpers ← mixin ← client.py）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
