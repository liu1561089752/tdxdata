# -*- coding: utf-8 -*-
"""7615 PB 响应信封剥壳（JSON 头 → zlib → base64 多层套娃）。

独立于 `hq_extra` / `hq_pb`，消除两侧的双向循环导入；同时统一走
`zliblimit.inflate_limited` 强制解压体积上限。
"""
from __future__ import annotations

import base64
import zlib

from .. import errors
from . import zliblimit

__all__ = ["peel"]

_B64 = frozenset(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=")


def peel(body: bytes) -> bytes:
    """把响应外壳一层层剥掉：JSON 头 → zlib → base64 →（可能再一轮）。

    实测三种外壳且会套娃：
    * `{"Length": "N","AttachLog": ""}` + `base64(protobuf)`
    * `{"Length": "N","AttachLog": ""}` + `zlib(base64(protobuf))`
    * `{"AttachLog": ""}` + 裸 protobuf

    最多剥 4 轮，遇到超限 `zliblimit` 时显式上抛 `ProtocolError`。
    """
    for _ in range(4):
        moved = False
        if body[:1] == b"{":                       # 1) JSON 头
            k = body.find(b"}")
            if k > 0:
                body = body[k + 1:]
                moved = True
        if body[:1] == b"\x78":                    # 2) zlib
            try:
                body = zliblimit.inflate_limited(body, context="探测链剥 zlib 层时的")
                moved = True
            except errors.ProtocolError:
                raise
            except zlib.error:
                # 「0x78 开头但解不开」= 形似而非 zlib，继续走 base64/裸 protobuf 探测
                pass
        probe = body[:120]                         # 3) base64 文本
        if probe and sum(1 for c in probe if c in _B64) > len(probe) * 0.95:
            s = bytes(c for c in body if c in _B64)
            for cut in range(4):
                t = s[:len(s) - cut] if cut else s
                try:
                    dec = base64.b64decode(t + b"=" * ((4 - len(t) % 4) % 4))
                except Exception:                  # noqa: BLE001
                    continue
                if len(dec) >= 4:
                    body = dec
                    moved = True
                    break
        if not moved:
            break
    return body
