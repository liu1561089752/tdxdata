# -*- coding: utf-8 -*-
"""APK 7615 实测新 PB 通道（PBFJB/PBGbbq/PBAuction/PBXgsg/PBONEZJLX + call_pb）离线单测。

使用 `tests/fixtures/pb_new/` 中真实 7615 服务器抓包回包验证解码器与 Client 封装，
完全离线运行（不建连、不触网）。
"""
from __future__ import annotations

import base64
from datetime import datetime
from pathlib import Path

import pytest

import tdxdata
from tdxdata import errors, timeliness as tl
from tdxdata._engine import hq_pb, pb_api

_FIX_DIR = Path(__file__).resolve().parent / "fixtures" / "pb_new"
_CLS = getattr(tdxdata, "Client")


def _bare_client():
    """构造离线 Client 实例（不触网、不碰真实 TCP 连接）。"""
    c = _CLS.__new__(_CLS)
    c._probe_allowed = False
    c._clock_probe = False
    c._clock = tl.FakeClock(datetime(2026, 12, 17, 16, 0, 0))
    c._last_call = {}
    c._in_cal = False
    c._pb_products = {
        "pb_zstdde": {
            "cmd": "HQServ.PBZSTDDE",
            "ctl": 17,
            "params": {"Code": "600519", "Setcode": 1},
        },
        "pb_raw_b64": {
            "cmd": "HQServ.PBCustom",
            "ctl": 18,
            "params": "Base64:" + base64.b64encode(b"\x0a\x02\x28\x00").decode("ascii"),
        },
    }
    return c


def test_decode_price_distribution_fixture():
    body = (_FIX_DIR / "pbfjb_600519.bin").read_bytes()
    cols, rows = hq_pb.decode_price_distribution(body)
    assert cols == ["price", "vol", "buy_vol", "sell_vol"]
    assert len(rows) > 100
    assert rows[0]["price"] is not None and rows[0]["price"] > 1000.0
    vol_sum = sum(r["vol"] or 0 for r in rows)
    assert vol_sum == 23910
    assert "Price" in rows[0]["raw"]


def test_decode_gbbq_fixture():
    body = (_FIX_DIR / "pbgbbq_600519.bin").read_bytes()
    cols, rows = hq_pb.decode_gbbq(body)
    assert cols[:2] == ["date", "category"]
    assert len(rows) == 46
    div_rows = [r for r in rows if r["category"] == 1]
    cap_rows = [r for r in rows if r["category"] != 1]
    assert div_rows and cap_rows
    by_date = {r["date"]: r for r in div_rows}
    assert abs(by_date["2025-06-26"]["cash_dividend_per_10"] - 276.73) < 0.01
    assert abs(by_date["2026-12-18"]["cash_dividend_per_10"] - 256.0) < 0.01
    assert by_date["2025-06-26"]["pre_float_wan"] is None
    assert cap_rows[0]["pre_total_wan"] is not None


def test_decode_auction_fixture():
    body = (_FIX_DIR / "pbauction_600519.bin").read_bytes()
    cols, rows = hq_pb.decode_auction(body)
    assert cols == ["time", "second", "price", "vol", "leave_qty"]
    assert len(rows) == 20
    assert rows[0]["time"] == "09:15:02"
    assert rows[0]["second"] == 33302
    assert rows[0]["price"] == 1505.0
    assert rows[0]["vol"] == 15


def test_decode_ipo_calendar_fixture():
    body = (_FIX_DIR / "pbxgsg_type0.bin").read_bytes()
    cols, rows = hq_pb.decode_ipo_calendar(body)
    assert "apply_code" in cols and "issue_price" in cols
    assert len(rows) == 8
    codes = {r["code"] for r in rows}
    assert "920316" in codes
    item = next(r for r in rows if r["code"] == "920316")
    assert item["name"] == "鑫巨宏"
    assert item["apply_date"] == "2026-12-23"


def test_decode_stock_capital_flow_fixture():
    body = (_FIX_DIR / "pbonezjlx_600519.bin").read_bytes()
    cols, rows = hq_pb.decode_stock_capital_flow(body)
    assert cols == ["date", "vol_sum", "amount_sum", "trade_count"]
    assert len(rows) >= 5
    first = rows[0]
    assert first["date"] == "2026-12-17"
    assert abs(first["vol_sum"] - 23909.63) < 0.05
    assert first["trade_count"] == 19270
    assert isinstance(first["raw"]["Vol"], list) and first["raw"]["Vol"]


def test_client_new_pb_methods_with_real_fixtures(monkeypatch):
    c = _bare_client()
    monkeypatch.setattr(hq_pb, "_call_peeled", lambda cmd, ctl, args, tries=4: {
        "HQServ.PBFJB": (_FIX_DIR / "pbfjb_600519.bin").read_bytes(),
        "HQServ.PBGbbq": (_FIX_DIR / "pbgbbq_600519.bin").read_bytes(),
        "HQServ.PBAuction": (_FIX_DIR / "pbauction_600519.bin").read_bytes(),
        "HQServ.PBXgsg": (_FIX_DIR / "pbxgsg_type0.bin").read_bytes(),
        "HQServ.PBONEZJLX": (_FIX_DIR / "pbonezjlx_600519.bin").read_bytes(),
    }[cmd])

    t_fjb = c.get_price_distribution("600519")
    assert len(t_fjb) > 100 and t_fjb.provenance.as_of is None

    t_gbbq = c.get_gbbq("600519")
    assert len(t_gbbq) == 46
    assert t_gbbq.provenance.as_of == t_gbbq.rows[-1]["date"]

    t_auc = c.get_auction("600519")
    assert len(t_auc) == 20 and t_auc.rows[0]["time"] == "09:15:02"

    t_ipo = c.get_ipo_calendar(kind=0)
    assert len(t_ipo) == 8

    t_flow = c.get_stock_capital_flow("600519")
    assert t_flow.rows[0]["date"] == "2026-12-17"
    assert t_flow.provenance.as_of == "2026-12-17"

    with pytest.raises(errors.ParamError):
        c.get_ipo_calendar(kind=2)


def test_client_new_pb_methods_raise_empty_result_on_none(monkeypatch):
    c = _bare_client()
    monkeypatch.setattr(hq_pb, "_call_peeled", lambda *a, **k: None)

    for fn in (
        lambda: c.get_price_distribution("600519"),
        lambda: c.get_gbbq("600519"),
        lambda: c.get_auction("600519"),
        lambda: c.get_ipo_calendar(),
        lambda: c.get_stock_capital_flow("600519"),
    ):
        with pytest.raises(errors.EmptyResult):
            fn()


def test_client_call_pb_dispatch_and_validation(monkeypatch):
    c = _bare_client()
    recorded = []

    def fake_call_pb(cmd, ctl=None, args=None, tries=4):
        recorded.append((cmd, ctl, args, tries))
        return {"ok": True, "cmd": cmd}

    monkeypatch.setattr(pb_api, "call_pb", fake_call_pb)

    # 1) pb_products 键名 + 默认 JSON 参数编码
    res = c.call_pb("pb_zstdde", tries=3)
    assert res["ok"] and recorded[-1][0] == "HQServ.PBZSTDDE"
    assert recorded[-1][1] == 17
    assert b'"600519"' in recorded[-1][2]
    assert recorded[-1][3] == 3

    # 2) Base64 字符串解码
    c.call_pb("pb_raw_b64")
    assert recorded[-1][2] == b"\x0a\x02\x28\x00"

    # 3) 原始 PB 命令直接从 pb_specs 解析
    c.call_pb("HQServ.PBAuction", args=b"\x0a\x02\x28\x00")
    assert recorded[-1][:3] == ("HQServ.PBAuction", None, b"\x0a\x02\x28\x00")

    # 4) 未知命令且未传 ctl → NotSupportedError
    with pytest.raises(errors.NotSupportedError):
        c.call_pb("HQServ.UnknownPBCommand")
