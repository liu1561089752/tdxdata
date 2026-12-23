# -*- coding: utf-8 -*-
"""`tdxdata._client`：`Client` 的实现体（私有包，拆分自 `tdxdata/client.py`）。

内部 import 顺序（硬约定，别调换）：
  1. `helpers`（纯模块级函数/常量，不 import 任何 mixin）；
  2. 各 mixin 模块（catalog / guard / state / pipeline / dc_api / market_* / sections_api），
     彼此**不互相 import**，只从 `helpers` 与 `tdxdata.*` 取名字；
  3. `tdxdata.client` 门面 import 全部 mixin 并组 `Client`；
     并把 `_catalog` / `_templates` / `_warn_if_date_stale` 注入 `helpers` 占位名。

本包**不导出任何公开名**（`tdxdata.__all__` 不变）。
"""
