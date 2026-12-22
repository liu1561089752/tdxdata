# -*- coding: utf-8 -*-
"""`tdxdata.cli` 离线与桩测试（不建连、不触网）。"""
from __future__ import annotations

import json

import tdxdata
from tdxdata import cli
from tdxdata.models import Bar, Bars, Dataset, ProductInfo, Table


def test_cli_help_and_version(capsys):
    assert cli.main([]) == 0
    out = capsys.readouterr().out
    assert "doctor" in out and "products" in out and "cmds" in out


def test_cli_doctor_json_and_text(capsys):
    assert cli.main(["doctor", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["version"] == tdxdata.__version__
    assert payload["products"] == 525
    assert payload["pb_products"] == 50
    # v0.4 合入 unlock 分支：ctl_map 800 → 802（+2 条目录外命令）、dead 37 → 40（+3 条旧名/备用名）
    # T07b：`tjcb_sy` 实测证伪移出 dead → 39
    assert payload["ctl_map"]["total"] == 802
    assert payload["tiers"]["dead"] == 39

    assert cli.main(["doctor"]) == 0
    text = capsys.readouterr().out
    assert "525" in text and "802" in text


def test_cli_products_and_pb_products(capsys):
    assert cli.main(["products", "--search", "lhb", "--limit", "5", "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert items and any(it["name"] == "lhb" for it in items)

    assert cli.main(["products", "--pb", "--limit", "0", "--json"]) == 0
    pb_items = json.loads(capsys.readouterr().out)
    assert len(pb_items) == 50


def test_cli_cmds_and_caps(capsys):
    assert cli.main(["cmds", "--ns", "CWServ.", "--tier", "dead", "--limit", "0", "--json"]) == 0
    dead_cmds = json.loads(capsys.readouterr().out)
    assert dead_cmds and all(c["tier"] == "dead" for c in dead_cmds)

    assert cli.main(["caps", "--instrument", "hk", "--available", "--json"]) == 0
    hk_caps = json.loads(capsys.readouterr().out)
    assert hk_caps and all(c["instrument"] == "hk" and c["available"] for c in hk_caps)


def test_cli_cmds_status_includes_channel_ok(capsys):
    """`cmds --status channel_ok` 列出 13 条（arch §4.1 的发现入口）。"""
    assert cli.main(["cmds", "--status", "channel_ok", "--limit", "50", "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert len(items) == 13, len(items)
    assert all(it["status"] == "channel_ok" for it in items)
    assert "CWServ.ph_zt_lhb_sy_ggxq_kzz" in [it["cmd"] for it in items]
    assert all(it["tier"] in (None, "probe_ok") for it in items), "channel_ok 不该出现在别的档"

    assert cli.main(["cmds", "--status", "dead", "--limit", "0", "--json"]) == 0
    dead = json.loads(capsys.readouterr().out)
    assert len(dead) == 39
    assert all(it["status"] == "dead" for it in dead)

    assert cli.main(["cmds", "--status", "all", "--limit", "0", "--json"]) == 0
    every = json.loads(capsys.readouterr().out)
    assert len(every) == 802


def test_cli_products_status_filter(capsys):
    """`products --status`：产品表按 `ctlmap.status()` 过滤。"""
    assert cli.main(["products", "--status", "all", "--limit", "0", "--json"]) == 0
    all_items = json.loads(capsys.readouterr().out)
    assert len(all_items) == 525
    assert all("status" in it for it in all_items)

    assert cli.main(["products", "--status", "verified", "--limit", "0", "--json"]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert 400 < len(verified) < 525
    assert all(it["status"] == "verified" for it in verified)

    # channel_ok 不是产品（arch §4.1）：表格产品与 PB 产品都过滤不到任何一条
    assert cli.main(["products", "--status", "channel_ok", "--limit", "0", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert cli.main(["products", "--pb", "--status", "channel_ok", "--limit", "0", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []

    # T07b 后表格产品里已无 dead 条目（`tjcb_sy` 移入 verified）；PB 里仍 1 条（cwsearch）
    assert cli.main(["products", "--status", "dead", "--limit", "0", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert cli.main(["products", "--pb", "--status", "dead", "--limit", "0", "--json"]) == 0
    dead_pb = json.loads(capsys.readouterr().out)
    assert [it["name"] for it in dead_pb] == ["cwsearch"], dead_pb
    # `tjcb_sy` 现归 verified
    assert cli.main(["products", "--status", "verified", "--search", "tjcb_sy",
                     "--limit", "0", "--json"]) == 0
    names = [it["name"] for it in json.loads(capsys.readouterr().out)]
    assert "tjcb_sy" in names, names


def test_cli_get_and_bars_with_fake_client(monkeypatch, capsys):
    class _FakeCli:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def close(self):
            return None

        def get(self, name, allow_empty=False, mapped=False, **kw):
            tbl = Table(cols=["N001", "N002"], rows=[["2026-10-30", "12.5"]], cmd="CWServ.fake")
            return Dataset(name=name, table=tbl, params=[kw])

        def get_bars(self, code, period="day", count=20, adjust=None):
            return Bars([
                Bar(market=1, code=code, date="20261030", open=10.0, high=11.0,
                    low=9.5, close=10.5, vol=100.0, amount=105000.0, period=period),
            ])

        def call_pb(self, target, ctl=None, args=None, *, tries=2):
            if target == "pb_table":
                return (["k", "v"], [{"k": "a", "v": 1}])
            return {"target": target, "ctl": ctl, "args": args}

        def get_gbbq(self, symbol):
            return Table(cols=["date", "category"], rows=[{"date": "2026-06-26", "category": 1}], cmd="HQServ.PBGbbq")

        def get_ipo_calendar(self, kind=0):
            return Table(cols=["code", "name"], rows=[{"code": "920316", "name": "鑫巨宏"}], cmd="HQServ.PBXgsg")

        def get_order_book(self, symbol):
            return Table(cols=["code", "price", "bid1", "ask1"],
                         rows=[{"code": "600519", "price": 1512.0, "bid1": 1512.0, "ask1": 1512.03}],
                         cmd="HQServ.PBHQInfo")

        def get_intraday_signals(self, *, kind=0):
            return Table(cols=["date", "time", "code1", "name1"],
                         rows=[{"date": "2026-12-17", "time": "09:46", "code1": "002354", "name1": "天娱数科"}],
                         cmd="HQServ.PBPzxh")

        def get_intraday_dde(self, symbol, *, kind=0):
            return Table(cols=["minute_index", "code", "value"],
                         rows=[{"minute_index": 0, "code": symbol, "value": 94787296.0}],
                         cmd="HQServ.PBZSTDDE")

        def get_stock_tips(self, symbol):
            return Table(cols=["code", "type", "tip"],
                         rows=[{"code": symbol, "type": 1, "tip": "分红提示"}],
                         cmd="HQServ.PBTipinfo")

    monkeypatch.setattr(cli, "Client", _FakeCli)

    assert cli.main(["get", "lhb", "--date", "2026-10-30", "--format", "csv"]) == 0
    csv_out = capsys.readouterr().out
    assert csv_out.splitlines() == ["N001,N002", "2026-10-30,12.5"]

    assert cli.main(["bars", "600519", "--count", "1", "--json"]) == 0
    bars_payload = json.loads(capsys.readouterr().out)
    assert bars_payload["data"][0]["code"] == "600519"
    assert bars_payload["data"][0]["close"] == 10.5

    assert cli.main(["pb", "pb_zstdde", "--ctl", "17", "--args", '{"Code":"600519"}', "--json"]) == 0
    pb_payload = json.loads(capsys.readouterr().out)
    assert pb_payload == {"target": "pb_zstdde", "ctl": 17, "args": {"Code": "600519"}}

    assert cli.main(["gbbq", "600519", "--format", "csv"]) == 0
    assert capsys.readouterr().out.splitlines() == ["date,category", "2026-06-26,1"]

    assert cli.main(["ipo", "--kind", "0", "--format", "csv"]) == 0
    assert capsys.readouterr().out.splitlines() == ["code,name", "920316,鑫巨宏"]

    assert cli.main(["book", "600519", "--format", "csv"]) == 0
    assert capsys.readouterr().out.splitlines() == ["code,price,bid1,ask1", "600519,1512.0,1512.0,1512.03"]

    assert cli.main(["signals", "--format", "csv"]) == 0
    assert capsys.readouterr().out.splitlines() == ["date,time,code1,name1", "2026-12-17,09:46,002354,天娱数科"]

    assert cli.main(["dde", "600519", "--format", "csv"]) == 0
    assert capsys.readouterr().out.splitlines() == ["minute_index,code,value", "0,600519,94787296.0"]

    assert cli.main(["tips", "600519", "--format", "csv"]) == 0
    assert capsys.readouterr().out.splitlines() == ["code,type,tip", "600519,1,分红提示"]
