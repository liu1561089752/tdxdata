# -*- coding: utf-8 -*-
"""`tdxdata` 零依赖命令行入口（`python -m tdxdata` / `tdxdata`）。

子命令分两类：
* **纯离线（不建连）**：`doctor`、`products`、`cmds`、`caps`；
* **实时取数（7615 TCP）**：`get`、`bars`、`pb`、`gbbq`、`ipo`、`book`、`signals`、`dde`、`tips`。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Sequence

from . import Client, __version__
from ._engine import ctlmap
from .capabilities import CAPABILITIES, INSTRUMENTS
from .domains import DOMAINS
from .enums import Adjust
from .errors import TdxError


def collect_doctor_info() -> dict[str, Any]:
    """收集离线诊断信息（版本号、目录规模、分域统计、能力边界统计）。"""
    c = Client()
    try:
        prods = c.products()
        pb_prods = c.pb_products()
        doms = c.domains()
    finally:
        c.close()

    domain_counts: dict[str, int] = {}
    for p in prods:
        domain_counts[p.domain] = domain_counts.get(p.domain, 0) + 1

    st = ctlmap.stats()
    tiers: dict[str, int] = {}
    for cmd in ctlmap.names():
        key = ctlmap.tier_for(cmd) or "unverified"
        tiers[key] = tiers.get(key, 0) + 1

    caps_yes = sum(1 for item in CAPABILITIES if item.available)
    return {
        "version": __version__,
        "python": "%d.%d.%d" % sys.version_info[:3],
        "package_dir": os.path.dirname(os.path.abspath(__file__)),
        "products": len(prods),
        "pb_products": len(pb_prods),
        "domains_declared": len(DOMAINS),
        "domains_active": len(doms),
        "domain_counts": domain_counts,
        "ctl_map": st,
        "tiers": tiers,
        "capabilities": {
            "total": len(CAPABILITIES),
            "available": caps_yes,
            "unavailable": len(CAPABILITIES) - caps_yes,
        },
    }


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _format_grid(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """用等宽纯文本渲染简易表格，零第三方依赖。"""
    str_rows = [["" if cell is None else str(cell) for cell in row] for row in rows]
    widths = [len(str(h)) for h in headers]
    for row in str_rows:
        for idx, cell in enumerate(row):
            if idx < len(widths):
                widths[idx] = max(widths[idx], len(cell))
    sep = "  "
    lines = [
        sep.join(str(h).ljust(widths[i]) for i, h in enumerate(headers)),
        sep.join("-" * widths[i] for i in range(len(headers))),
    ]
    for row in str_rows:
        lines.append(sep.join(
            (row[i] if i < len(row) else "").ljust(widths[i])
            for i in range(len(headers))
        ))
    return "\n".join(lines)


def _cmd_doctor(args: argparse.Namespace) -> int:
    info = collect_doctor_info()
    if args.json:
        _print_json(info)
        return 0
    cm = info["ctl_map"]
    tiers = info["tiers"]
    caps = info["capabilities"]
    print(f"tdxdata {info['version']} (Python {info['python']})")
    print(f"Package : {info['package_dir']}")
    print(f"Products: {info['products']} 表格产品 + {info['pb_products']} 非表格/PB产品"
          f"（{info['domains_active']}/{info['domains_declared']} 个域）")
    print(f"Commands: {cm.get('total', 0)} 条（with_params={cm.get('with_params', 0)}, "
          f"verified={tiers.get('verified', 0)}, probe_ok={tiers.get('probe_ok', 0)}, "
          f"dead={tiers.get('dead', 0)}, unverified={tiers.get('unverified', 0)}）")
    print(f"Caps    : {caps['total']} 项（可用 {caps['available']} / 不可用 {caps['unavailable']}）")
    return 0


def _cmd_products(args: argparse.Namespace) -> int:
    c = Client()
    try:
        items = (c.pb_products(domain=args.domain, keyword=args.search)
                 if args.pb
                 else c.products(domain=args.domain, keyword=args.search))
    finally:
        c.close()

    # `--status`：按 `ctlmap.status()` 的产品化口径过滤（verified/channel_ok/dead/probe_ok/all）。
    # 产品表本身是"正向证据"，绝大多数命中 verified；`dead`/`channel_ok` 是留痕，
    # 用来发现"产品表与证据文件口径冲突"的条目（如 `tjcb_sy`，见映射文档 §5）。
    want_status = getattr(args, "status", None) or "all"
    if want_status != "all":
        items = [p for p in items if ctlmap.status(p.cmd) == want_status]

    total = len(items)
    if args.limit and args.limit > 0:
        items = items[:args.limit]

    if args.json:
        _print_json([{
            "name": p.name, "domain": p.domain, "ctl": p.ctl,
            "cmd": p.cmd, "params": p.params,
            "status": ctlmap.status(p.cmd),
        } for p in items])
        return 0

    if not items:
        print("未找到匹配产品。")
        return 0
    rows = [(p.name, p.domain, p.ctl_hex, p.cmd, ctlmap.status(p.cmd) or "-")
            for p in items]
    print(_format_grid(("名称", "域", "ctl", "命令", "status"), rows))
    if len(items) < total:
        print(f"... 显示 {len(items)}/{total} 条（可用 --limit 0 查看全部）")
    return 0


def _cmd_cmds(args: argparse.Namespace) -> int:
    kw = (args.search or "").strip().lower()
    want_status = getattr(args, "status", None)
    matched = []
    for cmd in ctlmap.names(args.ns or ""):
        if kw and kw not in cmd.lower():
            continue
        tier = ctlmap.tier_for(cmd)
        status = ctlmap.status(cmd)
        # `--status` 走产品化口径（含 channel_ok）；`--tier` 保留旧的三档口径
        if want_status and want_status != "all":
            if status != want_status:
                continue
        elif args.tier and (tier or "none") != args.tier:
            continue
        matched.append({
            "cmd": cmd,
            "ctl": ctlmap.ctl_for(cmd),
            "form": ctlmap.form_for(cmd),
            "tier": tier,
            "status": status,
            "params": ctlmap.params_for(cmd),
        })

    total = len(matched)
    if args.limit and args.limit > 0:
        matched = matched[:args.limit]

    if args.json:
        _print_json(matched)
        return 0

    if not matched:
        print("未找到匹配命令。")
        return 0
    rows = [(m["cmd"], m["ctl"], m["form"], m["tier"] or "-", m["status"] or "-")
            for m in matched]
    print(_format_grid(("命令", "ctl", "form", "tier", "status"), rows))
    if len(matched) < total:
        print(f"... 显示 {len(matched)}/{total} 条（可用 --limit 0 查看全部）")
    return 0


def _cmd_caps(args: argparse.Namespace) -> int:
    inst = (args.instrument or "").strip().lower() or None
    items = [
        c for c in CAPABILITIES
        if (inst is None or c.instrument == inst)
        and (not args.available or c.available)
    ]
    if args.json:
        _print_json([{
            "instrument": c.instrument,
            "instrument_label": INSTRUMENTS.get(c.instrument, c.instrument),
            "name": c.name,
            "interface": c.interface,
            "available": c.available,
            "reason": c.reason,
            "workaround": c.workaround,
        } for c in items])
        return 0
    if not items:
        print("未找到匹配能力项。")
        return 0
    rows = [(c.instrument, "OK" if c.available else "NO", c.interface or "-", c.name)
            for c in items]
    print(_format_grid(("品种", "可用", "接口", "能力"), rows))
    return 0


def _emit_table(table: Any, fmt: str, limit: int) -> int:
    """按 table/json/csv 格式输出 Table 或 Dataset 对象。"""
    if fmt == "json":
        print(table.to_json(indent=2))
    elif fmt == "csv":
        sys.stdout.write(table.to_csv())
    else:
        rows = table.rows[:limit] if limit and limit > 0 else table.rows
        if not table.cols:
            name = getattr(table, "name", None) or getattr(table, "cmd", "table")
            print(f"{name}: 0 列 × {len(table)} 行")
            return 0
        print(_format_grid(table.cols, [[r.get(col) for col in table.cols] for r in rows]))
        if len(rows) < len(table.rows):
            print(f"... 显示 {len(rows)}/{len(table.rows)} 行")
    return 0


def _cmd_get(args: argparse.Namespace) -> int:
    kw: dict[str, Any] = {}
    if args.code is not None:
        kw["code"] = args.code
    if args.date is not None:
        kw["date"] = args.date
    with Client() as c:
        ds = c.get(args.product, allow_empty=args.allow_empty,
                   mapped=args.mapped, **kw)
    return _emit_table(ds, args.format, args.limit)


def _cmd_pb(args: argparse.Namespace) -> int:
    raw_args: Any = None
    if args.args is not None:
        try:
            raw_args = json.loads(args.args)
        except json.JSONDecodeError:
            raw_args = args.args
    with Client() as c:
        res = c.call_pb(args.target, ctl=args.ctl, args=raw_args)
    if args.json:
        if isinstance(res, tuple) and len(res) == 2:
            _print_json({"cols": res[0], "rows": res[1]})
        else:
            _print_json(res)
        return 0
    if isinstance(res, tuple) and len(res) == 2 and isinstance(res[0], list):
        cols, rows = res
        show = rows[:args.limit] if args.limit and args.limit > 0 else rows
        print(_format_grid(cols, [[r.get(col) for col in cols] for r in show]))
        if len(show) < len(rows):
            print(f"... 显示 {len(show)}/{len(rows)} 行")
    else:
        _print_json(res)
    return 0


def _cmd_gbbq(args: argparse.Namespace) -> int:
    with Client() as c:
        tbl = c.get_gbbq(args.code)
    return _emit_table(tbl, args.format, args.limit)


def _cmd_ipo(args: argparse.Namespace) -> int:
    with Client() as c:
        tbl = c.get_ipo_calendar(kind=args.kind)
    return _emit_table(tbl, args.format, args.limit)


def _cmd_book(args: argparse.Namespace) -> int:
    with Client() as c:
        tbl = c.get_order_book(args.code)
    return _emit_table(tbl, args.format, args.limit)


def _add_table_output_args(parser: argparse.ArgumentParser, *,
                           default_format: str = "table",
                           default_limit: int = 30) -> None:
    """为表格返回类子命令注册统一的 `--format` 与 `--limit` 参数。"""
    parser.add_argument("--format", choices=("table", "json", "csv"), default=default_format,
                        help=f"输出格式（默认 {default_format}）")
    parser.add_argument("--limit", type=int, default=default_limit,
                        help=f"table 模式最多显示行数（默认 {default_limit}）")


def _cmd_signals(args: argparse.Namespace) -> int:
    with Client() as c:
        tbl = c.get_intraday_signals(kind=args.kind)
    return _emit_table(tbl, args.format, args.limit)


def _cmd_dde(args: argparse.Namespace) -> int:
    with Client() as c:
        tbl = c.get_intraday_dde(args.code, kind=args.kind)
    return _emit_table(tbl, args.format, args.limit)


def _cmd_tips(args: argparse.Namespace) -> int:
    with Client() as c:
        tbl = c.get_stock_tips(args.code)
    return _emit_table(tbl, args.format, args.limit)


def _cmd_bars(args: argparse.Namespace) -> int:
    adj_map = {"none": Adjust.NONE, "qfq": Adjust.QFQ, "hfq": Adjust.HFQ}
    adjust = adj_map[args.adjust]
    with Client() as c:
        bars = c.get_bars(args.code, period=args.period, count=args.count, adjust=adjust)
    if args.json:
        print(bars.to_json(indent=2))
        return 0
    if not bars:
        print("无 K 线数据。")
        return 0
    rows = [(b.date, b.time or "-", b.open, b.high, b.low, b.close, b.vol, b.amount)
            for b in bars]
    print(_format_grid(("日期", "时间", "开", "高", "低", "收", "量(手)", "额(元)"), rows))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """构造命令行解析器。"""
    parser = argparse.ArgumentParser(
        prog="tdxdata",
        description="tdxdata —— 通达信 7615 纯标准库客户端命令行工具",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_doc = sub.add_parser("doctor", help="离线自检：版本、产品数、命令目录与能力统计")
    p_doc.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_doc.set_defaults(func=_cmd_doctor)

    p_prod = sub.add_parser("products", help="离线检索 525 个表格产品 / 50 个 PB 产品")
    p_prod.add_argument("--domain", help="按数据域精确过滤")
    p_prod.add_argument("--search", "-s", help="按名称/命令/域关键词模糊过滤")
    p_prod.add_argument("--pb", action="store_true", help="改为查询 50 个非表格/PB 产品")
    p_prod.add_argument("--status",
                        choices=("verified", "channel_ok", "dead", "probe_ok", "all"),
                        default="all",
                        help="按 ctlmap.status() 状态过滤（默认 all 不过滤；"
                             "verified/dead 等用于发现口径冲突条目）")
    p_prod.add_argument("--limit", type=int, default=30, help="最多显示条数（0 为不限，默认 30）")
    p_prod.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_prod.set_defaults(func=_cmd_products)

    p_cmd = sub.add_parser("cmds", help="离线检索 802 条命令目录（ctl / form / tier / status）")
    p_cmd.add_argument("--ns", help="按命令前缀过滤（如 CWServ. / HQServ.）")
    p_cmd.add_argument("--search", "-s", help="按命令名关键词过滤")
    p_cmd.add_argument("--tier", choices=("verified", "probe_ok", "dead", "none"),
                       help="按实测状态分档过滤（旧口径，等价于 tier_for）")
    p_cmd.add_argument("--status",
                       choices=("verified", "channel_ok", "dead", "probe_ok", "all"),
                       help="按 ctlmap.status() 产品化口径过滤（含 channel_ok 13 条；all 为不过滤）")
    p_cmd.add_argument("--limit", type=int, default=30, help="最多显示条数（0 为不限，默认 30）")
    p_cmd.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_cmd.set_defaults(func=_cmd_cmds)

    p_cap = sub.add_parser("caps", help="离线查看品种与接口能力边界矩阵")
    p_cap.add_argument("--instrument", "-i", help="按品种码过滤（如 a_share / hk / futures）")
    p_cap.add_argument("--available", action="store_true", help="仅显示可用能力")
    p_cap.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_cap.set_defaults(func=_cmd_caps)

    p_get = sub.add_parser("get", help="实时读取指定数据产品（Client.get）")
    p_get.add_argument("product", help="产品名（可用 products 子命令查询）")
    p_get.add_argument("--code", help="证券代码（替换 @code@ / #code#）")
    p_get.add_argument("--date", help="日期（替换 #date# 等日期占位符）")
    p_get.add_argument("--mapped", action="store_true", help="启用标准字段映射")
    p_get.add_argument("--allow-empty", action="store_true", help="0 行时不抛错")
    _add_table_output_args(p_get)
    p_get.set_defaults(func=_cmd_get)

    p_bars = sub.add_parser("bars", help="实时读取 K 线（Client.get_bars）")
    p_bars.add_argument("code", help="6 位证券代码")
    p_bars.add_argument("--period", default="day", help="周期（day/week/month/1m/5m/15m/30m/60m）")
    p_bars.add_argument("--count", type=int, default=20, help="根数（默认 20）")
    p_bars.add_argument("--adjust", choices=("none", "qfq", "hfq"), default="none",
                        help="复权方式（默认 none）")
    p_bars.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_bars.set_defaults(func=_cmd_bars)

    p_pb = sub.add_parser("pb", help="直调 PB / 非表格通道（Client.call_pb）")
    p_pb.add_argument("target", help="pb_products 键名或原始命令名（如 pb_zstdde / HQServ.PBAuction）")
    p_pb.add_argument("--ctl", type=int, help="覆盖通道 ctl（十进制整数）")
    p_pb.add_argument("--args", help="请求参数：JSON 字符串或 Base64:... 原文")
    p_pb.add_argument("--limit", type=int, default=30, help="表格输出最多显示行数（默认 30）")
    p_pb.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_pb.set_defaults(func=_cmd_pb)

    p_gbbq = sub.add_parser("gbbq", help="实时读取股本变迁与真实除权除息（Client.get_gbbq）")
    p_gbbq.add_argument("code", help="6 位证券代码")
    _add_table_output_args(p_gbbq)
    p_gbbq.set_defaults(func=_cmd_gbbq)

    p_ipo = sub.add_parser("ipo", help="实时读取新股申购日历（Client.get_ipo_calendar）")
    p_ipo.add_argument("--kind", type=int, choices=(0, 1), default=0,
                       help="0=A股（默认），1=港股")
    _add_table_output_args(p_ipo)
    p_ipo.set_defaults(func=_cmd_ipo)

    p_book = sub.add_parser("book", help="实时读取个股五档盘口与详情（Client.get_order_book）")
    p_book.add_argument("code", help="6 位证券代码")
    _add_table_output_args(p_book, default_format="json")
    p_book.set_defaults(func=_cmd_book)

    p_sig = sub.add_parser("signals", help="实时读取盘中异动信号流（Client.get_intraday_signals）")
    p_sig.add_argument("--kind", type=int, default=0, help="信号分类（默认 0）")
    _add_table_output_args(p_sig)
    p_sig.set_defaults(func=_cmd_signals)

    p_dde = sub.add_parser("dde", help="实时读取个股分时 DDE 序列（Client.get_intraday_dde）")
    p_dde.add_argument("code", help="6 位证券代码")
    p_dde.add_argument("--kind", type=int, default=0, help="统计口径（默认 0）")
    _add_table_output_args(p_dde)
    p_dde.set_defaults(func=_cmd_dde)

    p_tips = sub.add_parser("tips", help="实时读取个股重要提示/除权预告（Client.get_stock_tips）")
    p_tips.add_argument("code", help="6 位证券代码")
    _add_table_output_args(p_tips)
    p_tips.set_defaults(func=_cmd_tips)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 主入口，返回进程退出码。"""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args))
    except (TdxError, KeyError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1
