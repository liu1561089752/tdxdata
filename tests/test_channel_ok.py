# -*- coding: utf-8 -*-
r"""`channel_ok` 档（13 条：通道通、参数/数据未解）的离线契约（T15）。

为什么要单独一个文件
====================
`unlock/unsolved-20261221` 里 61 条实测中，13 条拿到 `ErrorCode=0` 的空骨架 ——
**通道通、但参数/数据未解**。它们的产品化处置是「只留痕、不产品化」（arch §4.1）：

* 唯一事实源 = `tdxdata/_engine/catalog/channel_ok.json`（13 条，含 `ctl/args/cols/note`）；
* `ctlmap.status(cmd) == "channel_ok"`，`ctl` 本来就在 `ctl_map` 里（可查、可发）；
* **不进** `products.json` / `pb_products`（不是产品，`get()` 够不着）；
* 服务端回 `ErrorCode=0` 空骨架 → `session.parse` 判 `EMPTY_RS` → `call()` 抛
  `EmptyResult`，消息追加「**通道通**…不是命令不存在」（**异常类不变**）；
* 其中 7 条历史 `verified: true` 的冲突由 `status()` 优先级覆盖（dead > channel_ok > verified）。

红线：本文件不出现 `Client(` / `Session(` / `AsyncClient(` 字面量
（`tools/gate.py` 会扫），裸对象用 `getattr(tdxdata, "Client").__new__(cls)` 造。

纯离线：只读 JSON / `ctlmap` 查表 / 假 `ask()` 桩 —— **零真实网络**。
"""
from __future__ import annotations

import json
import os
import threading

import pytest

import tdxdata
from tdxdata._engine import ctlmap
from tdxdata._engine import session as session_mod

_CLS = getattr(tdxdata, "Client")           # 红线：不写 `Client(` 字面量
errors = tdxdata.errors

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CHANNEL_OK = os.path.join(_ROOT, "tdxdata", "_engine", "catalog", "channel_ok.json")
_PRODUCTS = os.path.join(_ROOT, "tdxdata", "data", "products.json")
_REGISTRY = os.path.join(_ROOT, "research", "unlocked", "registry.json")

#: 能过 `session.parse()` 的「有列无行」回包（`ErrorCode=0` 空骨架的等价形态）。
_EMPTY_REPLY = b'{"ResultSets":[{"ColName":["N001"],"Content":[]}]}'
#: 空包（连响应都没有）。
_EMPTY_PACKET = b""


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _cmds() -> dict:
    return _load(_CHANNEL_OK)["commands"]


class _FakeSession:
    """假长连接：记录 `ask(ctl, cmd, args)`，回固定包。"""

    host = "fake-host:7615"
    alive = True

    def __init__(self, reply=_EMPTY_REPLY):
        self.calls = []
        self._reply = reply

    def ask(self, ctl, cmd, args, idle=4.0):
        self.calls.append((ctl, cmd, args))
        return self._reply

    def reconnect(self):
        pass

    def switch_host(self):
        pass

    def close(self):
        pass


class _FakePacer:
    """零延迟闸门替身（只替掉"睡 2.2 秒"，不碰限流判定）。"""

    limited_events = 0
    gap = 2.2

    def wait(self):
        pass

    def note_ok(self):
        pass

    def note_limited(self):
        return 0.0

    def stats(self):
        return {}


def _client(reply=_EMPTY_REPLY):
    c = _CLS.__new__(_CLS)
    c._probe_allowed = False
    c._clock_probe = False
    c._clock = None
    c._last_call = {}
    c._in_cal = False
    c._cal = {}
    c._cache = None
    c._products = {}
    c._pb_products = {}
    c._pacer = _FakePacer()
    c._sess = _FakeSession(reply)
    c._ensure_lock = threading.Lock()
    c._host = None
    c._timeout = 1.0
    c._gap = 0.0
    c._session_mod = session_mod
    return c


# ══════════════════════════════════════════════════════════════════════════
# 一、事实源：13 条、与 registry 对得上、字段形状
# ══════════════════════════════════════════════════════════════════════════
def test_channel_ok_has_13_records_matching_registry():
    """`channel_ok.json` 的 13 条 == registry 里 `status=CHANNEL_OK` 的 13 条。"""
    cmds = _cmds()
    assert len(cmds) == 13, len(cmds)
    targets = _load(_REGISTRY)["targets"]
    want = {k.replace(":", ".") for k, v in targets.items()
            if v.get("status") == "CHANNEL_OK"}
    assert set(cmds) == want, sorted(set(cmds) ^ want)


def test_record_shape_and_ctl_traceable_to_ctl_map():
    """每条记录：`ctl` 是 int 且 == `ctl_map[cmd].ctl`；`note` 非空；`args` 是 list 或说明串。"""
    cmds = _cmds()
    for cmd, rec in cmds.items():
        assert set(rec) >= {"ctl", "args", "cols", "note"}, (cmd, sorted(rec))
        assert isinstance(rec["ctl"], int), cmd
        assert ctlmap.ctl_for(cmd) == rec["ctl"], (
            "%s 的 ctl 与 ctl_map 不一致：%r ≠ %r"
            % (cmd, rec["ctl"], ctlmap.ctl_for(cmd)))
        # `args`：试过的参数（list）或"多组候选参数"的说明串（str）—— 都算留痕
        assert isinstance(rec["args"], (list, str)) and rec["args"], cmd
        assert isinstance(rec["note"], str) and rec["note"].strip(), cmd


# ══════════════════════════════════════════════════════════════════════════
# 二、status / channel_ok_for / stats（产品化口径）
# ══════════════════════════════════════════════════════════════════════════
def test_status_is_channel_ok_for_all_13():
    for cmd in _cmds():
        assert ctlmap.status(cmd) == "channel_ok", (
            "%s 的 status 应为 channel_ok，实际 %r" % (cmd, ctlmap.status(cmd)))
        rec = ctlmap.channel_ok_for(cmd)
        assert isinstance(rec, dict) and rec.get("ctl") == ctlmap.ctl_for(cmd), cmd
    assert ctlmap.stats()["channel_ok"] == 13


def test_channel_ok_for_returns_a_copy():
    """返回值是新 dict（不泄露缓存）：改它不会污染下一份。"""
    cmd = sorted(_cmds())[0]
    rec = ctlmap.channel_ok_for(cmd)
    rec["ctl"] = -1
    assert ctlmap.channel_ok_for(cmd)["ctl"] != -1
    assert ctlmap.channel_ok_for("CWServ.ph_agf10_gsjj") is None


def test_historical_verified_bool_conflicts_are_overridden_by_status():
    """7 条历史 `verified: true` 仍报 channel_ok（优先级 dead > channel_ok > verified）。"""
    conflicts = [c for c in _cmds() if (ctlmap.lookup(c) or {}).get("verified")]
    assert len(conflicts) == 7, sorted(conflicts)
    for cmd in conflicts:
        assert ctlmap.status(cmd) == "channel_ok", cmd


# ══════════════════════════════════════════════════════════════════════════
# 三、不是产品：不进 products / pb_products
# ══════════════════════════════════════════════════════════════════════════
def test_channel_ok_is_not_a_product():
    payload = _load(_PRODUCTS)
    product_cmds = {spec["cmd"] for spec in payload["products"].values()}
    pb_cmds = {spec["cmd"] for spec in payload["pb_products"].values()}
    overlap = set(_cmds()) & (product_cmds | pb_cmds)
    assert not overlap, "channel_ok 不该进产品表：%s" % sorted(overlap)
    assert 525 == len(payload["products"]) and 50 == len(payload["pb_products"])


# ══════════════════════════════════════════════════════════════════════════
# 四、调用语义：EMPTY_RS → EmptyResult（异常类不变）+「通道通」说明
# ══════════════════════════════════════════════════════════════════════════
@pytest.mark.parametrize("cmd", sorted(_cmds()))
def test_call_cmd_empty_rs_raises_emptyresult_with_hint(cmd):
    """13 条逐条：`call_cmd` 用目录 ctl 真的发一次 → `EMPTY_RS` → `EmptyResult` +「通道通」。"""
    c = _client(reply=_EMPTY_REPLY)
    with pytest.raises(errors.EmptyResult) as ei:
        c.call_cmd(cmd)
    assert type(ei.value) is errors.EmptyResult, "不许新造异常类"
    msg = str(ei.value)
    assert "通道通" in msg, msg
    assert "不是命令不存在" in msg, msg
    assert "有列无行" in msg, msg                     # 既有说明还在
    assert len(c._sess.calls) == 1, "channel_ok 档应当真的发了一次请求"
    sent_ctl, sent_cmd, _args = c._sess.calls[0]
    assert sent_cmd == cmd
    assert sent_ctl == ctlmap.ctl_for(cmd) == _cmds()[cmd]["ctl"]


def test_allow_empty_returns_empty_table_instead_of_raising():
    """`allow_empty=True`：走 `call()` 既有语义返回空 `Table`（不是另造一条）。"""
    cmd = sorted(_cmds())[0]
    c = _client(reply=_EMPTY_REPLY)
    table = c.call_cmd(cmd, allow_empty=True)
    assert isinstance(table, tdxdata.Table)
    assert table.rows == []
    assert table.cmd == cmd
    assert len(c._sess.calls) == 1


def test_empty_packet_also_carries_the_channel_ok_hint():
    """`EMPTY`（空包）分支同样保留异常类（`NotSupportedError`），消息带「通道通」。"""
    cmd = sorted(_cmds())[0]
    c = _client(reply=_EMPTY_PACKET)
    with pytest.raises(errors.NotSupportedError) as ei:
        c.call_cmd(cmd, retry=0)
    msg = str(ei.value)
    assert "通道通" in msg, msg
    assert "不是命令不存在" in msg, msg
