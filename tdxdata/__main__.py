# -*- coding: utf-8 -*-
"""允许通过 `python -m tdxdata` 直接启动命令行工具。"""
from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
