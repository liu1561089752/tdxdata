# tdxdata

**A 股行情与数据中心，一行 `import` 就能用。纯标准库，零第三方依赖。**

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)
![Tests](https://img.shields.io/badge/tests-2122%20passed-success)
![Products](https://img.shields.io/badge/%E6%95%B0%E6%8D%AE%E4%B8%AD%E5%BF%83%E4%BA%A7%E5%93%81-525-orange)
![License](https://img.shields.io/badge/license-MIT-green)

```python
import tdxdata

with tdxdata.Client() as c:
    bars = c.get_bars("600519", period="day", count=5, adjust=tdxdata.Adjust.QFQ)
    print(len(bars), bars[-1].date, bars[-1].close)
    # 5 20261026 1349.98
```

把 A 股的 K 线、分时、逐笔、五档报价，以及龙虎榜 / 财报 / 资金流等 **525 个数据产品**，
变成一个 `import` 就能调的 Python 对象。完整参考（全部 API、枚举、字段表、525 产品索引）
在 **[docs/REFERENCE.md](docs/REFERENCE.md)**。

---

## 为什么用它

| 你不需要… | 因为… |
|---|---|
| 安装通达信客户端 | 库直连公开行情服务器 |
| 注册账号 / 申请 API Key | 无需鉴权，装上就能取数 |
| 装第三方包 | 只用 `socket` / `struct` / `zlib` / `json`，`dependencies = []` |
| 学一套新的数据模型 | 返回普通的 dataclass / `Table` / 行对象，`.raw` 保留原始字段 |

反过来，**取不到的会明确抛异常，绝不返回假数据**：拿不到的品种 / 接口抛 `NotSupportedError`，
空结果抛 `EmptyResult`（不会给你一张 0 行的表冒充"没有数据"），参数写错抛 `ParamError`。
完整的能力边界表见 [docs/REFERENCE.md](docs/REFERENCE.md)。

---

## 安装

```bash
pip install git+https://github.com/liu1561089752/tdxdata.git
```

本地开发：

```bash
git clone https://github.com/liu1561089752/tdxdata.git
cd tdxdata
pip install -e ".[dev]"
```

要求 Python ≥ 3.10（Windows / Linux / macOS 均可，纯 socket，无编译依赖）。

---

## 三十秒上手

```python
import tdxdata

with tdxdata.Client() as c:
    # ① 日线（前复权，服务端算好给）；count > 416 自动翻页
    bars = c.get_bars("600519", period="day", count=120, adjust=tdxdata.Adjust.QFQ)
    print(bars[-1].date, bars[-1].close, bars[-1].vol)     # vol 单位恒为「手」

    # ② 当日分时（最多 240 点，含均价）
    mins = c.get_minutes("000001")

    # ③ 五档盘口与详细估值（买一~卖五 + 内外盘 + 市盈率 + 总市值）
    book = c.get_order_book("600519")
    print(book.rows[0]["bid1"], book.rows[0]["ask1"], book.rows[0]["pe_ttm"])

    # ④ 逐笔成交（自动翻页、按时间升序）；历史逐笔用 date=YYYYMMDD 回溯
    ticks = c.get_ticks("600519", count=300)
    hist = c.get_history_ticks("600519", date=20261216, count=200)

    # ⑤ 批量报价（A 股 / 港股 15 分钟延时 / 指数 / 板块）
    qs = c.get_quotes(["600519", "000001", "399001", "hk00700"])

    # ⑥ 数据中心产品（525 个表格产品 + 50 个 PB 通道）
    d = c.get("holiday")
    print(d.table.shape, d.table.cols[:3])
    print(d.rows[0])        # 行是 dict 语义，可按列名取值
    # 先查目录：只列「龙虎榜」相关产品
    for p in c.products(keyword="lhb")[:3]:
        print(p.name, p.domain, p.cmd)
```

只想拿几条报价的极简用法：

```python
import tdxdata

with tdxdata.Client() as c:
    print(c.get_bars("600519", "day", 5)[-1].close)
```

三种取数入口：`Client.get("产品名")` 取数据中心产品、`Client.call_cmd("命令名")` 直调命令目录、
`Client.call_pb("pb_...")` 直调 PB 通道；按代码取行情 / K 线则用 `get_bars()` / `get_quotes()` 等类型化方法。

---

## 能力一览

| 类别 | 能取什么 | 主要入口 |
|---|---|---|
| 行情 · K 线 | 日 / 周 / 月 / 季线、1 / 5 / 15 / 30 / 60 分钟线、前复权 / 后复权（服务端计算） | `get_bars()` |
| 行情 · 盘中 | 当日分时、五档盘口与估值、分价表、集合竞价、逐笔（当日 / 历史）、分时 DDE、异动信号 | `get_minutes()` `get_order_book()` `get_price_distribution()` `get_auction()` `get_ticks()` `get_history_ticks()` `get_intraday_dde()` `get_intraday_signals()` |
| 行情 · 批量 | 批量报价（多市场）、代码枚举、实时涨跌家数、代码 → 名称 | `get_quotes()` `get_universe()` `iter_universe()` `get_market_breadth()` `get_name()` |
| 行情 · 其它 | 板块清单与成分股、技术指标（由 K 线派生）、涨跌停价、期权链、期货日 K、真实除权股本、新股日历 | `get_boards()` `get_board_members()` `get_indicators()` `get_price_limits()` `get_option_chain()` `get_futures_bars()` `get_gbbq()` `get_ipo_calendar()` |
| 数据中心 | 龙虎榜 / 财报 / 资金流 / 分红 / 宏观 / 大盘统计等 **525 个表格产品**（17 个域） | `get("产品名")`；先用 `products()` / `domains()` 查目录 |
| 数据中心 · PB 通道 | 50 个非表格 / PB 扩展通道（五档、逐笔、除权、分时 DDE 等） | `call_pb("pb_...")` 或对应的类型化方法 |
| 其它 | F10 / 财务报表 / 分红融资、命令目录直调、能力自检、时效查询、限流统计 | `get_f10()` `get_finance()` `get_xdxr()` `call_cmd()` `call()` `capabilities()` `timeliness()` `rate_stats()` |

**取不到的关键边界（摘要，逐条原因见 [docs/REFERENCE.md](docs/REFERENCE.md)）**

- **行业板块成分股**取不到（只有概念板块能按板块取成分股）。
- **年线 / 3 分钟线**服务端返回 0 行，客户端显式拒绝。
- **港股 K 线 / 分时**无通道（港股 15 分钟延时报价与港股新股日历可用）。
- **单来源 IP 多连接并发提速**不可行：服务端按来源 IP 配额限流。
- **非价格序列不能当 K 线读**：`get_bars("880005")` 直接抛 `NotSupportedError`（涨跌家数不是价格）。

运行时自查：`c.capabilities(instrument="a_share")` 返回品种 × 接口 × 有无 × 依据 × 绕法，
纯静态注册表，一个请求都不发。

---

## 常用 API 速查

| 方法 | 返回 | 说明 |
|---|---|---|
| `products(domain=None, *, keyword=None)` | `list[ProductInfo]` | 525 个数据产品，按域或关键词过滤 |
| `pb_products(domain=None, *, keyword=None)` | `list[ProductInfo]` | 50 个非表格 / PB 扩展通道 |
| `get(name, **params)` | `Dataset` | 取一个数据中心产品，表格在 `.table`（可 `to_csv()` / `head()` / `filter()`） |
| `get_bars(symbol, period, count, adjust)` | `list[Bar]` | K 线，`count > 416` 自动翻页 |
| `get_minutes(symbol)` | `list[MinutePoint]` | 当日分时（最多 240 点，含均价） |
| `get_order_book(symbol)` | `Table` | 五档买卖盘 + 内外盘 / 市盈率 / 市值 |
| `get_ticks(symbol, count=200)` | `list[Tick]` | 逐笔成交，自动翻页，按时间升序 |
| `get_history_ticks(symbol, *, date=0, count=200)` | `Table` | 按日回溯逐笔（`date=YYYYMMDD`） |
| `get_quotes(symbols_, batch=100, on_missing="raise")` | `list[Quote]` | 批量报价；缺码成批补发，`on_missing` 三态可选 |
| `get_boards(kind)` / `get_board_members(board)` | `Table` | 板块清单（6 类）/ 概念板块成分股 |
| `get_indicators(symbol, indicators, period, count)` | `Table` | EMA / RSI 等技术指标，与 K 线行一一对应 |
| `get_price_limits(symbol, prev_close, is_st)` | `tuple` | `(涨停价, 跌停价)` |
| `get_f10(symbol, section)` / `get_finance(symbol, kind)` / `get_xdxr(symbol)` | `Table` | F10 / 财报 / 分红融资 |
| `get_capital_flow(symbols=None)` | `Table` | 资金流排行 / 单码 / 批量 |
| `get_market_breadth()` / `get_market_stat(kind)` | `Table` | 实时涨跌家数 / 历史涨跌停家数、行业涨跌、情绪 |
| `get_breadth(code, count, adjust)` | `Table` | 涨跌家数等非价格序列的命名字段版本（只支持日线） |
| `call_cmd(cmd, *, code=None, date=None, params=None)` | `Table` | 按 802 条命令目录自动填 `ctl` / 形态 / 占位符 |
| `call_pb(cmd, ctl=None, args=None)` | `tuple/dict/list` | 直调 PB 通道（含自定义 `HQServ.PB*`） |
| `capabilities(*, instrument=None, available_only=False)` | `Table` | 能力边界表；纯静态注册表，不发请求 |
| `timeliness(kind, **kw)` | `dict` | 取数前问时效：四态 + 服务器时刻 + 收盘截止 |
| `rate_stats()` | `dict` | 当前节流间隔、被限流次数、冷却主机数 |

完整的 API 一览（含参数默认值、返回字段、`AsyncClient` 镜像）见
[docs/REFERENCE.md「API 一览」](docs/REFERENCE.md)。

---

## 命令行（零依赖 CLI）

装完即用 `tdxdata` 或 `python -m tdxdata`：

```bash
tdxdata doctor                           # 离线自检：版本 / 产品与命令目录 / 能力统计
tdxdata products -s lhb                  # 按关键词检索产品目录（--pb 查 PB 通道）
tdxdata cmds --ns HQServ.PB --limit 20   # 检索命令目录
tdxdata caps --instrument a_share        # 看某个品种的能力边界
tdxdata get lhb --date 2026-10-30 --format csv
tdxdata book 600519                      # 五档盘口与详情（JSON）
```

---

## 关键口径（读之前先知道）

- **`vol` 单位恒为「手」**：`Bar` / `Quote` / `MinutePoint` / `Tick` 四者同单位，可直接比较、
  相加、相除；换算不四舍五入（可能带小数，如 `11398.72` 手）。**指数 / 板块分钟线的 `vol`
  是 `None`** —— 服务端那列是派生值，库不拿它冒充数据，原始值仍在 `raw["Volume"]`。
- **复权由服务端计算**：`adjust=tdxdata.Adjust.NONE / QFQ / HFQ`，不是本地乘系数；
  不同软件的后复权绝对值不可比。
- **代码有两义**：`000001` 是平安银行，上证指数要写 `999999`；`000300` 这类跨市场代码
  需显式指定市场，如 `("sh", "000300")`。一般直接传 6 位代码即可，市场自动判定。
- **不支持并发取数**：`concurrency` 参数已按实测结论移除（传入会 `TypeError`）；
  服务端按来源 IP 配额限流，多连接不会提速。库内建节流，用 `rate_stats()` 查限流状态。
- **返回语义**：`Table` 有 `.cols` / `.rows` / `.provenance`（来源与时效），行对象是
  dict 语义（可按列名取值，`raw` 保留服务端原列）；`Dataset` 是表格 + 产品元信息。
  **空结果抛 `EmptyResult`，不返回空表**；确实要空表请显式 `allow_empty=True`。
- **缓存默认关闭**（保持"每次都真的问服务端"的可预测语义）；需要时用
  `Client(cache=TTLCache(ttl=300))` 或 `Client(cache="auto")`（按每条命令的实测新鲜度定 TTL）。

---

## 数据规模（一句话）

**525 个数据产品**（覆盖 **17 个域**）、**50 个 PB 通道**、**802 条命令目录** ——
合起来构成 **575 条已注册接口总表**；另有 39 条命令服务端已无响应，发请求之前就拒绝。

产品表与命令目录都是代码里的静态注册表，可用 `products()` / `domains()` /
`tdxdata.ctlmap.names()` 现场自查，不必只信文档。

---

## 文档导航

| 文档 | 内容 |
|---|---|
| [docs/REFERENCE.md](docs/REFERENCE.md) | **完整参考**：能力边界、API 一览、枚举 / 字段 / 异常表、已知限制、数据可信度、附录 A1–A16（525 产品索引） |
| [接口维护总册.md](接口维护总册.md) | 575 条已注册接口总表与维护流程 |
| [docs/PERF.md](docs/PERF.md) | 性能基线与实测数据 |
| [docs/RELEASE.md](docs/RELEASE.md) | 发布流程与版本口径 |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | 抓包与真机验证记录（含 PB 通道细节） |
| [docs/ERROR-CODES.md](docs/ERROR-CODES.md) | 错误码与异常语义 |
| [CHANGELOG.md](CHANGELOG.md) | 变更历史 |

---

## 免责声明

本项目仅用于**学习与研究**，数据来自第三方公开服务器，不保证准确性、完整性与时效性。
**不构成任何投资建议**，请勿用于实盘交易决策或商业分发。使用前请自行确认符合当地法律法规
与数据源服务条款。

## 许可

[MIT](LICENSE)。数据来自第三方公开服务器，**本项目不拥有数据**，详见上方免责声明。
