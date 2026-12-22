# -*- coding: utf-8 -*-
"""产品表（`products.json`）的解析与列举 —— `_CatalogMixin`（v0.4 T17）。

缓存本体 `_CATALOG` / `_DATA` 与 `_h._catalog()` / `_templates()` 留在 `tdxdata.client`
（测试 monkeypatch 的是 `tdxdata.client._CATALOG` / `._DATA`，patch 目标不搬家），
这里经 `helpers` 的注入钩子取用（`_h._catalog()`）。
"""
from __future__ import annotations

import json
import os

from .. import errors
from ..models import ProductInfo
from . import helpers as _h


def _read_catalog(cat: dict, data_path: str, templates: dict | None = None) -> dict:
    """读一次 `products.json` 填进 `cat` 并返回（**进程级只读缓存**，ENG-014）。

    525 条产品规格随包发布、运行期不会变，所以"每个 Client 重读一次"是纯浪费
    （77 KB + 一次 JSON 解析 ≈ 1.5 ms/实例）。返回值里的两个 dict **不许原地修改**。
    缓存本体（`_CATALOG`）/ 路径（`_DATA`）留在 `tdxdata.client` —— 那是测试
    monkeypatch 的命名空间（patch 目标不搬家），本函数只按传入的对象干活。

    `templates` 给了就**顺手建好**「命令 → 参数模板」索引（v0.4 T25）：旧实现是
    "读完台账，等第一次 `_templates()` 再扫一遍 525 条"，两次遍历同一份数据。
    合到一趟只多 1 个循环体，省掉第二次遍历与一次"要不要建"的判断。
    """
    if not cat:
        if not os.path.exists(data_path):
            raise errors.TdxError("产品数据缺失：%s" % data_path)
        with open(data_path, encoding="utf-8") as f:   # 必须 with：裸 open 会漏句柄
            payload = json.load(f)
        products = payload.get("products", {})
        cat["products"] = products
        cat["pb_products"] = payload.get("pb_products", {})
        if templates is not None:
            _build_templates(products, templates)
    return cat


def _build_templates(products: dict, templates: dict) -> dict:
    """把台账里"参数是位置数组"的产品收成 `{cmd: params}`（只读，勿改）。

    索引本体（`_CMD_TEMPLATES`）留在 `tdxdata.client`（同样是 patch 目标不搬家）；
    别在每次取数时线性扫 525 条产品 —— 那是每请求 40 µs 的白烧。
    """
    if not templates:
        try:
            for _spec in products.values():
                cmd = _spec.get("cmd")
                params = _spec.get("params")
                if cmd and isinstance(params, list):
                    templates.setdefault(cmd, params)
        except Exception:               # noqa: BLE001  ← 台账读不出来不该挡住发请求
            pass
    return templates


class _CatalogMixin:
    """mixin: _CatalogMixin"""

    def _load_products(self) -> None:
        """挂上产品表（**进程级共享的只读缓存**，见 `_catalog()`）。

        ENG-014：以前每个 `Client()` 都重读一次 `products.json`（77 KB / ~1.5 ms / 重新
        JSON 解析一次）。525 条产品规格是**随包发布的只读数据**，10 个 Client 读 10 次纯浪费。
        现在模块级只读一次，所有实例共享同一份 dict —— ⚠️ 因此**谁都不许原地改**
        `self._products` / `self._pb_products`（要改请先 `dict(...)` 复制一份再改）。
        """
        cat = _h._catalog()
        self._products = cat["products"]
        self._pb_products = cat["pb_products"]

    @staticmethod
    def _filter_products(catalog_map: dict[str, dict],
                         domain: str | None = None,
                         keyword: str | None = None) -> list[ProductInfo]:
        """按域和关键词过滤产品字典，返回 `ProductInfo` 列表。"""
        kw = (keyword or "").strip().lower()
        out = []
        for name, spec in catalog_map.items():
            dom = spec.get("domain", "")
            if domain and dom != domain:
                continue
            if kw:
                cmd = str(spec.get("cmd", ""))
                if (kw not in name.lower()
                        and kw not in cmd.lower()
                        and kw not in dom.lower()):
                    continue
            out.append(ProductInfo(name=name, cmd=spec["cmd"], ctl=spec["ctl"],
                                   domain=dom, params=spec.get("params")))
        return out

    def products(self, domain: str | None = None, *,
                 keyword: str | None = None) -> list[ProductInfo]:
        """列出全部数据产品（525 条；可按域 `domain=` 或关键词 `keyword=` 过滤）。"""
        return self._filter_products(self._products, domain=domain, keyword=keyword)

    def pb_products(self, domain: str | None = None, *,
                    keyword: str | None = None) -> list[ProductInfo]:
        """列出全部非表格 / PB / JSON 卡片产品（40 条；可按 `domain=` / `keyword=` 过滤）。"""
        return self._filter_products(self._pb_products, domain=domain, keyword=keyword)

    def domains(self) -> list[str]:
        """列出有产品的域。"""
        return sorted({v.get("domain", "") for v in self._products.values()})
