# -*- coding: utf-8 -*-
r"""README / docs/REFERENCE.md 里的计数必须等于实际（T33，P1-8 防漂移）。

为什么单独一个文件
==================
`tests/test_readme_drift.py` 只管**生成块逐字等于生成函数**；README 里还有一批
**手写在正文/徽章里**的计数（产品数、PB 通道数、命令目录数、dead 条数、域数、
测试徽章）—— 那些没有生成函数，改一个数很容易只改一半（T29 就同步过一轮）。
这里把它们与**事实源**对账。

📁 **文件分工**（2026-12 起）：根 `README.md` 收敛成落地页（只留徽章与摘要），
旧正文里的长句与表格随完整参考迁到 `docs/REFERENCE.md`。所以本文件同时读两份：
- **徽章类**（产品徽章、测试徽章）查 `README.md`；
- **正文精确文案**（下表的「README 位置」列，现位于参考手册）查 `docs/REFERENCE.md`；
- **旧数字残留**两份都查（任一份回退都不行）。

| 位置（徽章在 README / 正文在 docs/REFERENCE.md） | 事实源 |
|---|---|
| 产品徽章 `-525-orange` + 正文「525 个数据产品」等 | `tdxdata/data/products.json` → `len(products)` |
| 「50 PB 通道」「50 个非表格/PB 扩展通道」 | `len(pb_products)` |
| 「802 条命令目录」「**802 条**」 | `ctlmap.stats()["total"]` |
| 「→ **39 条**」（dead） | `ctlmap.stats()["dead"]` + `ctlmap` 口径 |
| 「17 个域」 | `len(domains.DOMAINS)` / `len(set(domain_of(...)))` |
| 「575 条已注册接口总表（525 表格 + 50 非表格通道）」 | `len(products) + len(pb_products)` |
| 测试徽章 `tests-NNNN%20passed`（README） | **当前收集到的离线测试条数**（子进程 `--collect-only`） |

测试徽章那条是**活的对账**：加/删测试后徽章没跟着改，这里立刻红（`_collected_count()`
用子进程跑 `pytest --collect-only`，不递归执行、只收集；结果模块级缓存一次）。

另配 `tools/verify_v0_4.py` 做 45/13/3 与全量文档计数对账（脚本侧，可单独跑）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

import tdxdata
from tdxdata import domains
from tdxdata._engine import ctlmap

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_README = os.path.join(_ROOT, "README.md")
#: 完整参考（旧 README 的长正文已迁到这里；正文精确文案在它上面查）。
_REFERENCE = os.path.join(_ROOT, "docs", "REFERENCE.md")
_PRODUCTS = os.path.join(_ROOT, "tdxdata", "data", "products.json")

#: 产品/目录计数的期望值（改数必须三处同改：products.json、README、这里）
EXPECT_PRODUCTS = 525
EXPECT_PB_PRODUCTS = 50
EXPECT_TOTAL_CMDS = 802
EXPECT_DEAD = 39
EXPECT_CHANNEL_OK = 13
EXPECT_VERIFIED = 546
EXPECT_VERIFIED_ROWS = 422
EXPECT_FORM_MEASURED = 21
EXPECT_DOMAINS = 17


def _read() -> str:
    """读根 README（落地页：徽章 + 摘要）。"""
    with open(_README, encoding="utf-8", newline="") as fh:
        return fh.read()


def _read_reference() -> str:
    """读 docs/REFERENCE.md（完整参考：旧 README 的正文与全部生成块在此）。"""
    with open(_REFERENCE, encoding="utf-8", newline="") as fh:
        return fh.read()


def _load_products() -> dict:
    with open(_PRODUCTS, encoding="utf-8") as fh:
        return json.load(fh)


def _collected_count() -> int:
    """子进程收集 tests/ 的离线用例数（与全量跑的 passed 数同口径：`-m "not online"`）。"""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "--collect-only", "-q",
         "-p", "no:pylama", "-m", "not online"],
        cwd=_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, timeout=180)
    m = re.search(r"(\d+)\s+tests?\s+collected", proc.stdout)
    assert m, "收集测试数失败：\n%s" % proc.stdout[-800:]
    return int(m.group(1))


_COUNT = None


def _cached_count() -> int:
    global _COUNT
    if _COUNT is None:
        _COUNT = _collected_count()
    return _COUNT


# ══════════════════════════════════════════════════════════════════════════
# 一、产品徽章与正文（事实源 = products.json）
# ══════════════════════════════════════════════════════════════════════════
def test_product_badge_equals_json_products():
    """README 产品徽章 == `len(products) == 525`。"""
    text = _read()
    m = re.search(r"%E6%95%B0%E6%8D%AE%E4%B8%AD%E5%BF%83%E4%BA%A7%E5%93%81-(\d+)-orange", text)
    assert m, "README 里找不到产品徽章（数据中心产品-NNN-orange）"
    payload = _load_products()
    assert int(m.group(1)) == len(payload["products"]) == EXPECT_PRODUCTS, (
        "产品徽章 %s ≠ products.json 的 %d（见 docs/productization-mapping-v0.4.md 对账）"
        % (m.group(1), len(payload["products"])))


def test_pb_products_count_matches_json():
    """「50 PB 通道」这类正文计数 == `len(pb_products)`。"""
    payload = _load_products()
    n_pb = len(payload["pb_products"])
    assert n_pb == EXPECT_PB_PRODUCTS, "pb_products=%d（40→50，见 T07）" % n_pb
    text = _read_reference()
    for token in ("（525 个产品 + 50 PB 通道）",
                  "（525 个表格 + 50 个 PB 通道）",
                  "检索 525 个表格产品（--pb 查 50 个 PB 通道）",
                  "| 50 个非表格/PB 扩展通道清单 |",
                  "直调 `pb_products()` 50 个扩展通道"):
        assert token in text, "docs/REFERENCE.md 缺这句同步过的文案：%r" % token


def test_products_api_table_says_525():
    """API 表两行（`products()` / `pb_products()`）的条数 == JSON。"""
    payload = _load_products()
    text = _read_reference()
    assert ("| `list[ProductInfo]` | %d 个数据产品，支持按域或关键词过滤 |"
            % len(payload["products"])) in text
    assert ("| `list[ProductInfo]` | %d 个非表格/PB 扩展通道清单 |"
            % len(payload["pb_products"])) in text


# ══════════════════════════════════════════════════════════════════════════
# 二、命令目录 / dead / 域（事实源 = ctlmap.stats() / domains）
# ══════════════════════════════════════════════════════════════════════════
def test_ctlmap_stats_pinned():
    """`ctlmap.stats()` 的 6 个计数（与 tests/test_ctlmap.py、gate 第 3–5 条同口径）。"""
    st = ctlmap.stats()
    assert st["total"] == EXPECT_TOTAL_CMDS, st["total"]
    assert st["verified"] == EXPECT_VERIFIED, st["verified"]
    assert st["verified_rows"] == EXPECT_VERIFIED_ROWS, st["verified_rows"]
    assert st["dead"] == EXPECT_DEAD, st["dead"]
    assert st["channel_ok"] == EXPECT_CHANNEL_OK, st["channel_ok"]
    assert st["form_measured"] == EXPECT_FORM_MEASURED, st["form_measured"]


def test_readme_cmd_catalog_numbers_match_ctlmap():
    """README 的「802 条命令目录」「**802 条**」== `ctlmap.stats()['total']`。"""
    total = ctlmap.stats()["total"]
    text = _read_reference()
    assert total == EXPECT_TOTAL_CMDS == 802
    assert ("检索 %d 条命令目录" % total) in text
    assert ("按 %d 条命令目录自动填" % total) in text
    assert ("命令目录里有**%d 条**" % total) in text
    assert ("| 命令目录有**%d 条**" % total) in text or ("有**%d 条**" % total) in text


def test_readme_dead_count_matches_ctlmap():
    """README dead 条目的最终数 == `ctlmap.stats()['dead'] == 39`。"""
    dead_n = ctlmap.stats()["dead"]
    assert dead_n == EXPECT_DEAD == 39
    text = _read_reference()
    assert "→ **%d 条**" % dead_n in text, "README 的 dead 条数没跟上（应为 %d）" % dead_n


def test_readme_domain_count_matches_domains():
    """「17 个域」== `len(domains.DOMAINS)` == `products.json` 里实际出现的域数。"""
    payload = _load_products()
    used = {domains.domain_of(spec.get("cmd", "")) for spec in payload["products"].values()}
    assert len(domains.DOMAINS) == len(used) == EXPECT_DOMAINS
    assert ("525 个产品、%d 个域" % EXPECT_DOMAINS) in _read_reference()


def test_readme_catalog_total_equals_products_plus_pb():
    """「575 条已注册接口总表（525 表格 + 50 非表格通道）」== 525 + 50。"""
    payload = _load_products()
    n = len(payload["products"]) + len(payload["pb_products"])
    assert n == EXPECT_PRODUCTS + EXPECT_PB_PRODUCTS == 575
    assert ("%d 条已注册接口总表（%d 表格 + %d 非表格通道）"
            % (n, EXPECT_PRODUCTS, EXPECT_PB_PRODUCTS)) in _read_reference()


def test_readme_a16_heading_matches_products():
    """A16 索引标题的「（525 个）」== `len(products)`（标题随附录迁到参考手册）。"""
    text = _read_reference()
    assert ("### A16 数据中心产品索引（%d 个）" % len(_load_products()["products"])) in text


# ══════════════════════════════════════════════════════════════════════════
# 三、旧数字不许回来
# ══════════════════════════════════════════════════════════════════════════
def test_no_stale_numbers_left_in_readme():
    """v0.4 前的旧计数（502 产品 / 40 PB / 800 目录 / 542 总册 / 1816 测试）不许残留。

    **两份都查**：落地页（README.md）与完整参考（docs/REFERENCE.md）——
    只守一份的话，回退到旧数字只要写进另一份就逃掉了。
    """
    stale = ["502 个", "40 个 PB", "40 个非表格", "800 条命令目录", "542 条已注册",
             "tests-1816", "（502 个表格", "502 条产品"]
    for label, text in (("README.md", _read()),
                        ("docs/REFERENCE.md", _read_reference())):
        hits = [s for s in stale if s in text]
        assert not hits, "%s 里还有旧数字：%s（v0.4 应为 525/50/802/575）" % (label, hits)


# ══════════════════════════════════════════════════════════════════════════
# 四、测试徽章 = 实际收集到的离线用例数（活对账）
# ══════════════════════════════════════════════════════════════════════════
def test_readme_test_badge_equals_collected_count():
    """徽章 `tests-NNNN%20passed` 的数字 == 当前收集到的离线测试数（加测试要同步徽章）。"""
    text = _read()
    m = re.search(r"badge/tests-(\d+)%20passed", text)
    assert m, "README 里找不到测试徽章（tests-NNNN%20passed）"
    got = int(m.group(1))
    want = _cached_count()
    assert got == want, (
        "README 测试徽章写 %d，实际收集到 %d 条离线用例 —— 改了测试数就把徽章一起改" % (got, want))


def test_public_version_is_040():
    """README 的 API/版本没被顺手改坏（顺带钉一次包版本）。"""
    assert tdxdata.__version__ == "0.4.0"
