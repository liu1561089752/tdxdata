# 变更记录

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

---

## [0.4.0] — 2026-12-23

> 无破坏性变更（原「未发布」区已并入本次发布）。主要变化：unlock 45/13/3 落地、
> products 502→525 / pb_products 40→50、`client.py` 拆为 `tdxdata/_client/` 包、等价性能优化。

### v0.4 产品化与内部重构（2026-12-23）

- **合入 `unlock/unsolved-20261221` 研究成果（45 VERIFIED / 13 CHANNEL_OK / 3 DEAD）**：
  105 条未解接口攻坚结论全量落盘——45 条 VERIFIED 进产品表或具名方法
  （`products.json` + `pb_products`）；13 条定性为「通道通、当前账号空包」，登记
  `tdxdata/data/channel_ok.json`（`ctlmap.channel_ok_for()` / `status()`）；3 条定性 DEAD
  （`dead_cmds.json` 新增 `替代` 字段，`NotSupportedError` 提示替代入口）。
  事实源：`research/unlocked/registry.json`（对账守卫 `tests/test_unlock_registry.py`）。
- **产品面扩张**：`products` **502 → 525**（+23 条 VERIFIED 表格产品，`domains.py` 补 3 条分类规则）；
  `pb_products` **40 → 50**（+10 条 PB/bare 通道产品）；`ctl_map` **800 → 802**
  （补登记 `gzzt` / `queryCardInfoContainPB` 两条目录外硬遗漏）；
  `verified` **546**（其中 `tjcb_sy` 由 dead 实测转 verified，dead 由 40 收窄为 **39**）、
  `verified_rows` 422、`channel_ok` 13。目录合并（absorb）工具新增 `tools/merge_catalog.py`。
- **错误语义三类（离线可判别）**：`channel_ok` 空结果 `EmptyResult` 说明含「通道通」；
  DEAD 旧命令 `NotSupportedError` 给出替代名；带 `source` 元数据的产品丢缺助手 id 时
  `ParamError` 携 `source.how` 指路。`form=pb_raw` 在 `build_body` / `body_of` 抛 `ProtocolError`
  并指路 `call_pb` / `get_intraday_samples`。
- **可发现性**：`tdxdata cmds --status {verified,channel_ok,dead,probe_ok,all}`、
  `tdxdata products --status`；`capabilities` 文案同步。
- **`tdxdata/client.py` 拆分（3904 → 508 行门面）**：新增 `tdxdata/_client/` 包（10 个文件：
  `helpers`/`catalog`/`guard`/`state`/`pipeline`/`dc_api`/`market_kline`/`market_quotes`/
  `sections_api` + `__init__`），`Client` 由 8 个 mixin 按序组合，公开面零变化
  （`tests/test_client_split.py` 快照门禁）；新增 `tools/check_imports.py` 依赖方向体检（5 条判据，0 违规）。
- **性能（等价变换，公开契约不变；对照 0.3.0 基线）**：`session.parse` 单趟化 + dict 保序去重列并集
  （`parse_us` 0.64×、`parse_union_us` 0.67×）；`_ask_locked` 按 framing 预判收齐再判完整性；
  `datacenter.unwrap` 短包/魔数快路径（微基准 0.28×）；`ctlmap.fill` 预计算占位符键序 + 纯数字快路径
  （`build_body_us` 0.76×）；`pb` 局部绑定 + 单次解码文本判定（`pb_decode_us` 0.70×）；
  `get_cache_hit_us` ~118µs、`mem_mb` 0.99×。`import_ms` 持平（no-op 证据：可惰加载面 <15%，
  见 `docs/PERF.md` §二-8）。新增 `tools/bench.py`、`tools/bench_baseline_0.3.0.json`与
  回归门禁 `tests/test_bench_smoke.py`。

### 架构解耦与模块化重构（2026-12-17）

- **抽离 `tdxdata/sections/pb_channels.py`**：将 `Client` 内 10 个扩展 PB 通道方法收口到统一 `_fetch_pb_table` 引擎（统一 `as_of` 提取、`EmptyResult` 检查与 `_FetchSpec` 组装），消除 `client.py` 180+ 行重复传输闭包。
- **消除 `_engine/hq_pb.py` ↔ `_engine/hq_extra.py` 双向循环依赖**：将响应剥壳函数 `peel()` 独立抽至无环底层模块 `_engine/envelope.py`，移除 `hq_pb._call_peeled` 的函数内延迟 import；顺手清理 `hq_pb.decode_price_distribution` 重复解析 `head_cols` 的冗余代码。
- **CLI 标准化扩展**：在 `tdxdata/cli.py` 提取 `_add_table_output_args` 公共参数注册 helper 并新增 `dde`、`tips` 实时取数子命令。

### APK 7615 深度盘口与历史逐笔产品化（2026-12-17）

- **突破两项原不可用限制并补齐 5 条通道（`hq_pb` / `Client` / `AsyncClient` / `pb_specs.json` / `capabilities.py`）**：
  * `Client.get_order_book(symbol)`（`HQServ.PBHQInfo`，ctl `0x11` + `BspNum=5`）：打通**五档买卖盘**（`bid1`..`bid5` / `ask1`..`ask5` 及对应挂单量）、内外盘、成交笔数、量比、换手率、均价、涨跌停价、总市值与动态/TTM 市盈率（完整 `CwInfo`/`StatInfo` 保留在 `row["raw"]`）。
  * `Client.get_history_ticks(symbol, *, date=0, count=200, max_pages=20)`（`HQServ.PBEXTick`，ctl `0x11`）：突破 `PBTickEx` 仅限当日的限制，支持传入 `date=YYYYMMDD` **按日期回溯历史逐笔成交**，自动向前翻页去重并按时间升序排列。
  * `Client.get_intraday_dde(symbol, *, kind=0)`（`HQServ.PBZSTDDE`，ctl `0x11`）：个股分时 DDE 240 节点累计成交额与 4 组分档统计。
  * `Client.get_stock_tips(symbol)`（`HQServ.PBTipinfo`，ctl `0x12`）：个股分红实施、退市风险等重要提示列表。
  * `Client.get_intraday_signals(*, kind=0, last_hms=0)`（`HQServ.PBPzxh`，ctl `0x0F`）：盘中异动与板块信号流（触发时间、信号类型/描述、关联板块与标的）。
- **CLI 与文档/门禁同步**：新增 `book`、`signals` 子命令；在 `tests/fixtures/pb_new/` 增补 6 份实网回包夹具并在 `test_pb_channels_new.py`、`test_symbol_scope.py`、`test_meta_coverage.py`、`test_fetch_contract.py`、`test_cli.py` 补充全套覆盖（`1794 → 1813 passed`）。

### APK 7615 通道产品化（2026-12-17）

- **5 条实测 PB 通道完整产品化（`hq_pb` / `Client` / `AsyncClient` / `pb_specs.json` / `capabilities.py`）**：
  * `Client.get_price_distribution(symbol, *, date=0)`（`HQServ.PBFJB`，ctl `0x0E`）：分价表，归一化 `price`（元，原值÷1000）与 `vol` / `buy_vol` / `sell_vol`（手），实测 `600519` `vol_sum=23910` 手与 `get_quotes` VOL 一致。
  * `Client.get_gbbq(symbol)`（`HQServ.PBGbbq`，ctl `0x0F`）：真除权除息与股本变迁历史明细（区分 `category=1` 派现/送转/配股与 `category!=1` 前后流通/总股本万股）。
  * `Client.get_auction(symbol, *, count=200, include_close=True)`（`HQServ.PBAuction`，ctl `0x12`）：集合竞价逐秒试撮序列（`time`、`second`、`price`、`vol`、`leave_qty`）。
  * `Client.get_ipo_calendar(kind=0)`（`HQServ.PBXgsg`，ctl `0x0F`）：A 股（`kind=0`）/ 港股（`kind=1`）新股申购与待上市日历。
  * `Client.get_stock_capital_flow(symbol, *, only_today=False, count=30)`（`HQServ.PBONEZJLX`，ctl `0x12`）：单只个股历史/当日逐日资金流与成交汇总（未锚定的分档数组 `Vol`/`Amo`/`VolNum` 保留在 `row["raw"]`）。
- **PB 通道统一入口（`Client.call_pb` / `AsyncClient.call_pb`）**：支持传入 `pb_products()` 键名或原始命令名，自动处理 JSON 与 `Base64:...` 参数及 `pb_specs.json` 的 `ctl` 解析。
- **CLI 扩展（`tdxdata/cli.py`）**：新增 `pb`、`gbbq`、`ipo` 实时取数子命令。
- **离线实包测试与契约覆盖（`1772 → 1794 passed`）**：保存 `tests/fixtures/pb_new/*.bin` 5 份 7615 真实服务器回包夹具，新增 `tests/test_pb_channels_new.py` 并同步 `test_meta_coverage.py`、`test_fetch_contract.py`、`test_symbol_scope.py`、`test_cli.py` 与 `README.md`。

### 工程化与易用性优化（2026-12-17）

- **产品层占位符补齐（`client._fill`）**：支持 `ctlmap.DATE_PLACEHOLDER`（修复 `lzzdscj` 的 `#dateTime#` 残留）、`#SelfStock#`（`tdxrb_zxg`）等占位符及 `extra=` / `searchText=` 传参（`kb_ag` / `kb_ag_v2` 未传时仍保留 `{{searchText}}` App JS 模板语义）；升级 `test_all_products_fill_without_leftover` 全量正则守卫 502 个产品无残留。
- **产品检索与 PB 清单暴露**：`Client.products(domain=..., keyword=...)` 支持关键词过滤；新增 `Client.pb_products()` / `AsyncClient.pb_products()` 暴露 40 个非表格/PB 产品清单。
- **模型导出与切片增强**：`Table` 新增纯标准库 `to_csv()`、`head()`、`tail()`、`filter()`（保留 `provenance`），`Dataset` 新增 `to_csv()`。
- **零依赖 CLI**：新增 `tdxdata/cli.py` 与 `tdxdata/__main__.py`（`pyproject.toml` 注册 `tdxdata` 入口），提供 `doctor` / `products` / `cmds` / `caps` / `get` / `bars` 子命令。
- **文档与元数据校准**：合并 `接口维护总册.md` §5.4 H5 实证登记（7 条）；同步 `pyproject.toml`、`README.md`、`tdxdata/__init__.py`、`client.py`、`ctlmap.py`、`aio.py`、`domains.py`、`capabilities.py` 数值与表述漂移（502 产品 / 800 命令 / 37 dead / 147 revived / 17 域 / 1772 tests）。

### 登记落库·第二十八批（2026-11-20：2 条 ctl-only；**本轮扫描最后一批**）

- **`ctl_map` 798 → 800**（两条都只定性到「通道通」，**不进产品**，`products` 保持 502）：
  * `CWServ.ph_tdxdatacenter_jqrd`（ctl **30**，解禁日历）—— 全扫 ctl 29 = `-1002` /
    ctl 30 = `-1005`；`["0","1"]` 与 `["0",""]` 都回 **2 列空表** → 通道通、参数待定。
  * `CWServ.ph_zt_ybzx_ybzxsjwd`（ctl **28**，研报数据挖掘）—— 全扫 ctl 28 = `-1005`；
    `["00301",0,0,0,0,"1"]` 回 **2 列空表**；ctl 29 **connfail** → 参数待定。
- 两条都进总册 §5.3（109 → **111 条**）与目录「附2」（36 → **38 条**）。
- **断言同步**：`test_ctlmap` 的 `total`(798→800)/`forms base`(784→786)/`None` 档公式(798→800)、
  `test_placeholder_guard` 的 `skipped`(287→289)。**产品数 502 不变**。
- **本轮战役总账（HEAD c83813a → 现在，工作区未提交）**：
  | 指标 | HEAD | 现在 | 净变化 |
  |---|---|---|---|
  | `products`（`get()` 可达） | 424 | **502** | **+78** |
  | `pb_products`（非表格通道） | 36 | **40** | **+4** |
  | `products.json` 合计 | 460 | **542** | **+82** |
  | `ctl_map.commands` | 739 | **800** | **+61** |
  | `dead_cmds.json` | 184 | **37** | **−147**（累计移出 147 条，全部记入 `revived_cmds.json`） |
  | 总册 §2 条数 | 457 | **542** | **+85** |
  > 说明：`ctl_map` 净增 61 = 前 28 批新登记条目（含参数待定的 ctl-only）之和；
  > dead 减 147 = 两次修正（184 → 133 → 38 → 37），移出的 147 条与 `revived_cmds.json` 逐条对齐。

### 登记落库·第二十七批（2026-11-20：2 条 ctl-only；参数来自不可见页面变量）

- **`ctl_map` 796 → 798**（两条都只定性到「通道通」，**不进产品**，`products` 保持 502）：
  * `CWServ.ph_tdxdatacenter_tfp`（ctl **29**，停复牌）—— 全扫 ctl 28 = `-1002`；
    ctl 29 用 `["0"]` / `["1"]` / `["2"]` / `["3"]` **都是 `ErrorCode=0` 空表** → 通道通、参数待定。
  * `CWServ.ph_tdxdatacenter_yjyg`（ctl **30**，业绩预告）—— 全扫 ctl 29 = `-1002`；
    ctl 30 用 `["yjygtj","2026-11-19","1"]` / `["yjygtj","20261119","1"]` / `["yjygtj","","1"]`
    **都是 2 列空表** → 通道通、参数待定。
- **⚠️ 证据行写明了这类命令的正确下一步**：两条都是「通道已通、参数拿不到」的典型 ——
  页面用变量拼参数（`[globVal.curKey]`、`["yjygtj", d, "1"]`），而**那个页面不在语料里**，
  所以**参数来自不可见页面变量，需要真机抓一次**；按证据行提示走，别再盲试参数组合。
- 两条都进总册 §5.3（107 → **109 条**）与目录「附2」（34 → **36 条**）。
- **断言同步**：`test_ctlmap` 的 `total`(796→798)/`forms base`(782→784)/`None` 档公式(796→798)、
  `test_placeholder_guard` 的 `skipped`(285→287)。**产品数 502 不变**，故 `gate.py` 的
  `EXPECT_PRODUCTS` 与 4 个测试文件的产品计数本轮不动。

### 登记落库·第二十六批（2026-11-20：近 15 天日期日历表 1 条）

- **产品 501 → 502**：`jjsj` = `CWServ.ph_tdxdatacenter_jjsj`（ctl **30**，近 15 天日期+星期参考表，
  实测 **15 行 × 2 列** `rq` / `WeekDay`，如 `2026-11-13 星期五`）。`params` 原样 `["00101", ""]`
  —— `"00101"` 市场/子模式键、`""` 筛选位。`ctl_map` 同时 +1（795 → **796**）。
- **两个子模式只登记出数的那个**：`["00102",""]` 是**空回包**，`["00101",""]` 才出数
  （全扫：ctl 29 = `-1002` / ctl 30 = `-1005`）。
- **重复暴露提醒（写进目录补录 + `_meta`）**：它的 15×2 `rq`/`WeekDay` 与
  `ph_tdxdatacenter_cjsj` 的 `["00101",""]` 副模式**完全相同** —— 属**同一套日历表在两个命令下的
  重复暴露**（两条命令不同，ctl 都是 30），登记时保留两者，避免以后误判成「新表」。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(502)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(795→796)/`forms base`(781→782)/
  `None` 档公式(795→796)、`test_placeholder_guard` 的 `skipped`(284→285)。

### 登记落库·第二十五批（2026-11-20：3 条 ctl-only，全扫定性均不出数）

- **`ctl_map` 792 → 795**（三条都只定性到「通道通」，**不进产品**，`products` 保持 501）：
  * `CWServ.ph_tdxdatacenter_gdzjc_bdrzjcmx`（ctl **40**）—— 全扫 ctl 39 = `-1002`；
    ctl 40 用 `["00101","贵州茅台",0]` 回 `ErrorCode=0`，但**只有 1 行** `["贵州茅台","0"]`
    （明细 0 条）→ 通道通、参数待定，**不算出数**。
  * `CWServ.ph_tdxdatacenter_gdzjc_ggzjcbdmx`（ctl **40**）—— 同族；`["00102","600519",0]`
    回 `-1002` → 参数待定。
  * `CWServ.ph_tdxdatacenter_qfrl`（ctl **29**）—— 全扫 ctl 29 = `-1002`；ctl 30 **connfail**；
    `["1"]` 仍 `-1002` → 参数待定。
  三条都进总册 §5.3（104 → **107 条**）与目录「附2」（31 → **34 条**）。
- **断言同步**：`test_ctlmap` 的 `total`(792→795)/`forms base`(778→781)/`None` 档公式(792→795)、
  `test_placeholder_guard` 的 `skipped`(281→284)。**产品数 501 不变**，故 `gate.py` 的
  `EXPECT_PRODUCTS` 与 4 个测试文件的产品计数本轮不动。

### 登记落库·第二十四批（2026-11-20：股东增减持统计 ×2 + 机构持股报告期 1 条 + 1 条 ctl-only）

- **产品 498 → 501**（三条都是全扫/族内套用找到的新命令，同时补 `ctl_map`）：
  * `gdzjc_gdzc` = `CWServ.ph_tdxdatacenter_gdzjc_gdzc`（ctl **36**，股东增持统计，实测 **1 行 × 3 列**
    `["10","271093218.61","10"]`（笔数 / 金额 / 家数））。
  * `gdzjc_gdjc` = `CWServ.ph_tdxdatacenter_gdzjc_gdjc`（ctl **36**，股东减持统计，实测 **1 行 × 3 列**
    `["1","-437594407.4000","1"]`；同族同参）。
  * `jgcg_bgq` = `CWServ.ph_tdxdatacenter_jgcg`（ctl **30**，机构持股-可选报告期，实测 **4 行 × 1 列**
    `T002`：`20260930 / 20260630 / 20260331 / 20251231`；4 个 `0/1` 是统计口径，原样）。
  `ctl_map` 788 → **792**。全扫依据：gdzjc ctl 35 = `-1002` / ctl 36 出数；
  jgcg ctl 29 = `-1002` / ctl 30 = `-1005`，补参数后出数。
- **占位符处理（唯一需要说明的一处）**：`gdzjc_*` 的**第 2 槽是日期槽**，按仓库既有约定
  （`qhlhb_ccjg` / `zdsl_v2` 同例）登记为 `#date#`，而不是写死 `"2026-11-19"` ——
  `#date#` 的默认填充就是**带横线的 YYYY-MM-DD**，与本族实测格式一致；实测原值仍原样保留在
  `05-接口目录.md` 的参数列（那张表按设计就写原值）。其余槽位（`"00101"` 市场码、`0` 标志位）原样。
- **`ctl_map`-only 1 条**：`CWServ.ph_tdxdatacenter_gdzjc_zjctj`（ctl **36**，同族）——
  用 `["00101","2026-11-19",0]` 回 `-1002` → 参数待定；只进 `ctl_map` + 总册 §5.3 + 目录「附2」
  （30 → **31 条**），**不进产品**。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(501)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(788→792)/`forms base`(774→778)/
  `None` 档公式(788→792)、`test_placeholder_guard` 的 `skipped`(277→281)。

### 登记落库·第二十三批（2026-11-20：基金净值表现表 1 条 + 3 条 ctl-only；`sjscjj_*` 一族）

- **产品 497 → 498**：`sjscjj_hjjj` = `CWServ.ph_sjscjj_hjjj`（ctl **23**，基金净值表现表，
  实测 **62 行 × 8 列**（`N001..N007` + `zqsc`）；首行
  `国泰黄金ETF联接C / 004253 / 0.00 / 2.8199 / 11-19 / -5.82% / …`）。
  **无参命令**：`params` 就是 `[]`，**不加任何占位符**。`ctl_map` 同时 +1。
  全扫依据：同族代表 `ph_sjscjj_gpxj` 的 ctl 22 = `-1002` / ctl 23 = `-1005`，补参数后 hjjj 直接出数。
- **`ctl_map` 784 → 788**（另 3 条 ctl-only，**不进产品**）：
  * `CWServ.ph_sjscjj_gpxj`（ctl **23**）—— 全扫代表/本族基准：ctl 22 = `-1002` / ctl 23 = `-1005`。
  * `CWServ.ph_sjscjj_jjsx`（ctl **22**）—— ctl 22 = `-1002`（`["1"]`）；ctl 23 **connfail** → 参数待定。
  * `CWServ.ph_sjscjj_jjdb`（ctl **23**）—— `["00102","","1"]` 回 `ErrorCode=0` 但**内容几乎全空**
    （首集 1 行 `["1"]`、第二集 0 行）→ 通道通、参数待定，**不算出数**。
  三条进总册 §5.3（100 → **103 条**）与目录「附2」（27 → **30 条**）。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(498)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(784→788)/`forms base`(770→774)/
  `None` 档公式(784→788)、`test_placeholder_guard` 的 `skipped`(273→277)。

### 登记落库·第二十二批（2026-11-20：基金公司名录 + 规模历史 2 条）

- **产品 495 → 497**（两条都是池扫找回来的新命令，同时补 `ctl_map`，ctl 都是 **21**）：
  * `jjzt_jjjl` = `CWServ.ph_jjzt_jjjl`（**基金公司名录**，实测 **244 行 × 2 列 × 2 个结果集**；
    首行 `华夏基金（香港）`，随后 `安信基金 A` / `安联基金 A` / `博道基金 B`…（第 2 列是评级）；
    `params` 原样 `["00100", "", "", 0, 0]`：公司分类键 + 两个空串 + 两个标志位）。
  * `jjzt_jjgs` = `CWServ.ph_jjzt_jjgs`（**基金公司规模历史**，实测 **20 行 × 2 列**；
    首行 `["20211231","2407042241291.07"]`（日期 + 规模）；`params` 原样 `["1", 0]`）。
  `ctl_map` 782 → **784**。
- **池扫依据（写进目录补录说明）**：ctl 20 = `-1002`、**ctl 21 出数** —— 注意**不是猜的 22/23**，
  20 只是序列里的「前一个」；这再次印证「同族 ≠ 同 ctl、猜 ctl 会漏族」。
- **门禁证据源同步**：`tools/catalog/05-接口目录.md` 新增「2026-11-20 第二十二批补录（2 条）」
  （两条都在 gate_04 的产品 token 扫描区，ctl 写 `0x15`）；`接口维护总册.md` §2「基金与ETF」+2 →
  **537 条 = 497 表格 + 40 非表格通道**。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(497)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(782→784)/`forms base`(768→770)/
  `None` 档公式(782→784)、`test_placeholder_guard` 的 `skipped`(271→273)。

### 登记落库·第二十一批（2026-11-20：基金资料 1 条 + 4 条 ctl-only；小批次法则后首批）

- **产品 494 → 495**：`jjf10_jjzl` = `CWServ.ph_jjf10_jjzl`（ctl **22**，基金资料/关联基金列表，
  实测 **1 行 × 2 列 × 8 个结果集**，首集 `["000016","1"]`、后续如 `["001051","33"]`、
  `["005733","33"]`、`["022959","33"]`）。`params` 原样 `["510050"]` —— 基金代码**字面量**，
  不换 `@code@`。池扫依据：ctl 21 = `-1002` / ctl 22 = `-1005`，补参数后出数。`ctl_map` 同时 +1。
- **`ctl_map` 777 → 782**（另 4 条 ctl-only，**不进产品**）：
  * `CWServ.ph_jjf10_jjgszy`（ctl **24**）—— ctl 23 = `-1002`；ctl 24 出数但只有 **1×1**
    （`id="jjjl0000031"`）→ 属 **ID 查询辅助**，不单独做产品。
  * `CWServ.ph_jjf10_jjjlzy`（ctl **24**）—— ctl 23 = `-1002`；`["zcgp","510050"]` 仍 `-1005` → 参数待定。
  * `CWServ.ph_jjf10_v2_cc`（ctl **23**）—— ctl 22 = `-1002`；`["002","510050","2026-11-19",1,2]`
    回 **22 列空表** → 通道通、参数待定。
  * `CWServ.ph_jjf10_v2_zcjd`（ctl **25**）—— 池扫 ctl 25 = `-1005`；ctl 26 **connfail** →
    按 25 暂登、参数待定。
  四条都进总册 §5.3（96 → **100 条**）与目录「附2」（23 → **27 条**）。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(495)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(777→782)/`forms base`(763→768)/
  `None` 档公式(777→782)、`test_placeholder_guard` 的 `skipped`(266→271)。

### 登记落库·第二十批（2026-11-20：2 条 ctl-only；批量探测规模提醒）

- **`ctl_map` 775 → 777**（两条都只定性到「通道通」，**不进产品**，`products` 保持 494）：
  * `CWServ.ph_jjf10_reits`（ctl **23**）—— 族内 ctl 池命中（23 回 `-1005`）；
    `[]` 与 `["510050"]` 都还是 `-1005` → 参数待定。
  * `CWServ.ph_jjf10_xsjj`（ctl **22**）—— 池命中（ctl 21 = `-1002` / ctl 22 = `-1005`）；
    `["00101"]` 回 `ErrorCode=0` 但**内容全 null 的空骨架**（`[null,null,null,""]`）→ **不算出数**，
    按「通道通、参数待定」登记。
  两条都只进 `ctl_map`（最简形状、无 params）+ 总册 §5.3 + 目录「附2」（21 → **23 条**）。
- **⚠️ 批量探测规模提醒（写进 `05-接口目录.md` 说明区 + 这里）**：批量「族内 ctl 池」扫描时曾出现
  **探测速率异常**（14 次 / 25 分钟）；中止后单条对照仍正常（**12 行 / 1.79 s**）→ 说明**不是服务端
  限流**，而是批量脚本在大量 connfail 上被拖慢（每次 connfail 要 2 轮换机重试 ≈ 6–9 秒）。
  **结论：批量判定要控规模 —— 一轮 ≤ 20 条，别一次跑 60+ 条。**
- **断言同步**：`test_ctlmap` 的 `total`(775→777)/`forms base`(761→763)/`None` 档公式(775→777)、
  `test_placeholder_guard` 的 `skipped`(264→266)。**产品数 494 不变**，故 `gate.py` 的
  `EXPECT_PRODUCTS` 与 4 个测试文件的产品计数本轮不动。

### 登记落库·第十九批（2026-11-20：个股-行业指标入口 1 条 + 1 条 ctl-only；**20/20 命中**）

- **产品 493 → 494**：`jyfx_cpxgsj` = `CWServ.ph_agf10_jyfx_cpxgsj`（ctl **29**，
  个股-产品相关数据/行业指标入口，实测 **1 行 × 4 列**（`N001`/`N010`/`N009`/`N002`）；
  首行 `全国白酒产量 / M2200000018 / X210205 / 2`）。
  `params` 登记 `["00101", "@code@", ""]` —— **第 2 槽是股票代码槽，按约定换成 `@code@`**
  （`@code@` 默认值就是 600519，与实测逐字相同）；其余两槽原样。ctl 29 是全扫扫出来的
  （ctl 28 = `-1002` / ctl 29 = `-1005`，补参数后出数）。
- **`ctl_map` 773 → 775**：另登记 1 条 ctl-only `CWServ.ph_jjzt_lofjjfl`（ctl **24**，LOF 基金分类）——
  全扫 ctl 23 = `-1002` / ctl 24 = `-1005`，`["002","1"]` / `["002","0"]` 都是 `ErrorCode=0`
  空表（**15 列结构**）→ 通道已验证、参数待定；只进 `ctl_map` + 总册 §5.3 + 目录「附2」，**不进产品**。
- **方法论更新（`05-接口目录.md` 说明区）**：命中率 18/18 → **20/20**（五测，族数 8 → 15 → 18 → 20）。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(494)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(773→775)/`forms base`(759→761)/
  `None` 档公式(773→775)、`test_placeholder_guard` 的 `skipped`(262→264)。

### 登记落库·第十八批（2026-11-20：基金备选比较 + AI 分析大盘；全扫收尾 **18/18**）

- **产品 491 → 493**（两条都是全扫 17–48 找回来的新命令，同时补 `ctl_map`）：
  * `jjf10_jjbx` = `CWServ.ph_jjf10_jjbx`（ctl **22**，基金 F10-备选（比较），实测 **1 行 × 7 列**
    （3 个结果集，首集 7 列）；`params` 原样 `["510050"]` —— 基金代码**字面量**，不换 `@code@`）。
    全扫依据：ctl 21 = `-1002` / ctl 22 = `-1005`。
  * `aifxdp` = `CWServ.ph_aifxdp`（ctl **18**，AI 分析大盘，实测 **1 行 × 1 列**，值 `"30"`；
    `params` 原样 `["00101"]` 市场码）。全扫依据：ctl 17 = `-1002` / ctl 18 = **ok**。
  `ctl_map` 770 → **773**。
- **`ctl_map`-only 1 条**：`CWServ.ph_agf10_cw_zyzbxqy`（ctl **28**）—— 全扫 ctl 27 = `-1002`、
  ctl 28 = `ErrorCode=0` 空表（1 列结构）；`["1","",""]` 得合法空表 → 通道已验证、参数待定。
  ⚠️ 同类 `ph_agf10_cw_zyzbxqy_sy` 在 **ctl 31** —— 又一次「同族 ≠ 同 ctl」。
- **方法论更新（`05-接口目录.md` 说明区）**：命中率由 **15/15** 更新为 **18/18**
  （2026-11-20 四测，族数 8 → 15 → 18；仍全部落在相邻两个 ctl 上，个别直接 ok）。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(493)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(770→773)/`forms base`(756→759)/
  `None` 档公式(770→773)、`test_placeholder_guard` 的 `skipped`(259→262)。

### 登记落库·第十七批（2026-11-20：基金规模变动 + 个股特色；全扫 15/15 命中）

- **产品 489 → 491**（两条都是全扫 17–48 找回来的新命令，同时补 `ctl_map`）：
  * `jjf10_gmfexqy` = `CWServ.ph_jjf10_gmfexqy`（ctl **25**，基金 F10-规模/资产变动，
    主模式 `["jzcbd","510050",0]` 实测 **77 行 × 3 列**；副模式 `["gmbd","510050",0]` 实测 10 行 × 4 列）。
    `"jzcbd"` / `"gmbd"` 是**子类型键**（净值变动 / 规模变动）、`"510050"` 基金代码**字面量**
    （不换 `@code@`）、`0` 开关位。全扫依据：ctl 24 = `-1002` / ctl 25 = `-1005`。
  * `gsts` = `CWServ.ph_zt_gsts`（ctl **19**，个股特色，`["00202","1"]` 实测 **61 行 × 4 列**；
    `["00201","1"]` 回**合法空表**（4 列结构））。`"00201"`/`"00202"` 是子分类键、`"1"` 是标志位。
  `ctl_map` 768 → **770**。
- **方法论更新（`tools/catalog/05-接口目录.md` 说明区）**：命中率由 **8/8** 更新为 **15/15**
  （2026-11-20 三测，族数由 8 加到 15；仍全部落在相邻两个 ctl 上：前一个 `-1002`、后一个 `-1005`）。
- **门禁证据源同步**：`tools/catalog/05-接口目录.md` 新增「2026-11-20 第十七批补录（2 条）」
  （含副模式说明）；`接口维护总册.md` §2 的「其他」「涨停与题材」各 +1 →
  **531 条 = 491 表格 + 40 非表格通道**。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(491)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(768→770)/`forms base`(754→756)/
  `None` 档公式(768→770)、`test_placeholder_guard` 的 `skipped`(257→259)。
- 口径备注：`gsts` 的 `domain` 由 `domain_of()` 机械判为**涨停与题材**（规则里 `ph_zt` 先命中），
  与它的语义（个股特色）不完全一致 —— 与 `tdxrb_*` 那批同理，属已知的机械分类副产物，不影响判据。

### 登记落库·第十六批（2026-11-20：财经事件 1 条 + 1 条 ctl-only + 债券 F10 负结果定案）

- **产品 488 → 489**：`cjsj` = `CWServ.ph_tdxdatacenter_cjsj`（ctl **30**，财经事件，
  实测 **115 行 × 8 列** `N001..N008`；副模式 `["00101",""]` 回 9 行 × 2 列 `rq` / `WeekDay` 本周日期表）。
  `params` 原样 `["00102", ""]` —— `"00102"` 是子模式（事件列表）、`""` 是筛选位。ctl 30 是全扫
  扫出来的（ctl 29 = `-1002` / ctl 30 = `-1005`，补参数后出数）。`ctl_map` 同时 +1。
- **`ctl_map` 766 → 768**：另登记 1 条 ctl-only `CWServ.ph_jjzt_dkzj`（ctl **20**，全扫命中回 `-1002`；
  `[]` 与 ctl 21 都不通）—— 不进产品，只进 `ctl_map` + 总册 §5.3 + 目录「附2」。
- **债券 F10 8 条负结果定案（写进总册 §5.3 证据格 + 备注块）**：这 8 条（ctl 21 / 22，已在
  `ctl_map`）又试了 **6 种参数形状**（`["00102","113050",0,1]` / `["113050"]` / `["001","113050"]` /
  `["00101","113050",""]` / `["113050","00101"]` / `[1,"113050"]` / `["110043"]`），**全部 `-1005`**
  → **命令确实存在（router 有），但服务端查库一律失败**；暂时不可用，**原因在服务端数据侧、
  不是参数形状**，后面别再重复试参数。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(489)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(766→768)/`forms base`(752→754)/
  `None` 档公式(766→768)、`test_placeholder_guard` 的 `skipped`(255→257)。

### 登记落库·第十五批（2026-11-20：10 条 ctl-only；**更正 55 号「服务端没有这些命令」的负结论**）

> 性质同第九批：只登记 `ctl`，**不加产品**（参数未定）。`products` 保持 488、`ctl_map` 756 → **766**。

- **债券 F10 一族 8 条 + 另 2 条，全部由「全扫 17–48」找回**：
  * ctl **22**：`ph_zqf10_zqdb` / `zqll` / `zqpj` / `zqgk` / `zgsm` / `glpz` —— 实测 `-1005`
    （= 命令已实现、参数进了库）；`glpz` 的全扫对照是 ctl 21 = `-1002`、ctl 22 = `-1005`。
  * ctl **21**：`ph_zqf10_xqy`（`-1005`）；`ph_zqf10_sy`（⚠️ ctl 21 / 22 **均 connfail**，
    未定性 —— `sy` 可能另属一个 ctl，按族暂登 21，证据行已如实标注）。
  * ctl **23**：`ph_jjf10_bxxqy`（ctl 22 = `-1002` / ctl 23 = `-1005`；`["1","510050",0]` 得
    `ErrorCode=0` 空表，结构合法）。
  * ctl **30**：`ph_tdxdatacenter_cgfx`（ctl 29 = `-1002` / ctl 30 = `-1005`；`[]` 仍 `-1005`，参数待定）。
- **⚠️ 更正（55 号负结论作废）**：55 号原文写「债券 F10 8 条：不是没找到 ctl，是**服务端没有这些命令**」，
  依据是 ctl 24/25/26 全 connfail + 抓包 0 命中。本轮全扫证明它们在 **ctl 21 / 22 上都有响应**
  （`-1002` / `-1005`）。**错因 = 稀疏猜 ctl 得出的否定结论不可靠**：`connfail` 只说明
  「这个 ctl 不认这个名字」，推不出「服务端没有这个命令」；**否定结论必须靠全扫 ctl（12–48）
  或抓包实证**。更正已同时写进 `接口维护总册.md` §5.3 的证据表下方。
- **断言同步**：`test_ctlmap` 的 `total`(756→766)/`forms base`(742→752)/`None` 档公式(756→766)、
  `test_placeholder_guard` 的 `skipped`(245→255)。**产品数 488 不变**，故 `gate.py` 的
  `EXPECT_PRODUCTS` 与 4 个测试文件的产品计数本轮不动。

### 登记落库·第十四批（2026-11-20：3 条产品 + 3 条 ctl-only，全扫 8/8 命中）

- **产品 485 → 488**（三条都是**全扫 17–48 找回来的新命令**，同时补 `ctl_map`）：
  * `jjf10_etfzj` = `CWServ.ph_jjf10_etfzj`（ctl **23**，基金 F10-ETF 折算/清单，实测 **484 行 × 7 列**，
    `params` 原样 `["00101", "510050"]`：市场码 + 基金码**字面量**，不换 `@code@`）；
  * `zx_fkc` = `CWServ.ph_zx_fkc`（ctl **18**，资讯-风口快查，实测 **20 行 × 12 列**，
    `params` 原样 `["00101", 1, ""]`：市场码 / 页码开关 / 空筛选位）；
  * `gbgd_gjd` = `CWServ.ph_zt_gbgd_gjd`（ctl **23**，股东户数-报告期列表，实测 **4 行 × 1 列**，
    `params` 原样 `["00101", "", 0, 0]`；实测 4 个报告期 `20260930 / 20260630 / 20260331 / 20251231`）。
- **`ctl_map` 750 → 756**（+6）：另登记 3 条**通道已验证、参数未定**的
  `CWServ.ph_jjf10_cwxqy`(23) / `CWServ.ph_agf10_slsqy`(23) / `CWServ.ph_jjzt_jjgspk`(23) ——
  都是「ctl 22 回 `-1002`、ctl 23 回 `ErrorCode=0` 空表」，只进 `ctl_map` + 总册 §5.3 + 目录「附2」，**不进产品**。
- **方法论补强（`tools/catalog/05-接口目录.md` 说明区，紧跟「同族 ≠ 同 ctl」那条）**：
  **8/8 命中率** —— 全扫 8 个族代表命令（17–48 各 32 次）**8/8 全部命中**，且都落在**相邻两个 ctl**
  上（前一个回 `-1002`、后一个回 `-1005`）；说明上一轮那 75 条 connfail 里绝大多数其实是
  **ctl 猜错**，不是命令不存在。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(488)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(750→756)/`forms base`(736→742)/
  `None` 档公式(750→756)、`test_placeholder_guard` 的 `skipped`(239→245)。

### 登记落库·第十三批（2026-11-20：投资简报 1 条 + 「ctl 别按同族猜」）

- **产品 484 → 485**：`tjcb` = `CWServ.ph_tdxdatacenter_tjcb`（ctl **30**，投资简报 / 自选晨报，
  实测 **20 行 × 4 列**：`zqjc` / `zqdm` / `N001`(报告期) / `sc`；首行
  `通达海 / 301378 / 2026三季报 / 0`）。`params` 原样 `["zxcb", "1"]` —— `"zxcb"` 是子类型键、
  `"1"` 是页码，不换占位符。同时补了 `ctl_map` 条目（该命令原先不在表里）。`ctl_map` 749 → **750**。
- **方法论（重要，已写进 `tools/catalog/05-接口目录.md` 的说明区）——「ctl 靠猜会漏掉整个族」**：
  * 反例：按同族兄弟猜 33 / 35 / 37 / 39 / 41 —— **5 次全 connfail**；而库里同族的
    `tjcb_cwfx`/`tjcb_gdqk`/`tjcb_gsds`/`tjcb_scbx`/`tjcb_yjgl`/`tjcb_gzdb` 确实都是 ctl 35、
    `tdxrb_tjcb_sy` 是 39 —— **同族 ≠ 同 ctl**。
  * 正确做法：**12–48 全扫**（37 次，每族一条慢测）。ctl 29 回 `-1002`、ctl 30 回 `-1005`
    （两个都说明命令存在），再用页面声明参数 `["zxcb","1"]` 发 ctl 30 → **直接出 20 行**。
  * 同批 4 组对照全部正常 → 排除限流。
  * 结论：**`connfail` 只说明「这个 ctl 不认这个名字」，推不出「命令不存在」**；
    判定陌生命令要么全扫 ctl（12–48），要么从抓包里读真实 ctl。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(485)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(749→750)/`forms base`(735→736)/
  `None` 档公式(749→750)、`test_placeholder_guard` 的 `skipped`(238→239)。

### 登记落库·第十二批（2026-11-20：2 条新产品 + 「名字不认 ≠ 限流」的判定）

- **产品 482 → 484**（两条都是**新命令**，同时补了 `ctl_map` 条目）：
  * `zx_zsgz_gzzc` = `CWServ.ph_zx_zsgz_gzzc`（ctl **24**，指数估值-个股估值，实测 **1 行 × 14 列**，
    `params` 原样 `["00101", ""]`：`"00101"` 市场码、第二槽空串是筛选位；同族 `zx_gggz`
    也是 `["00102","920091",""]` 这种字面量写法）；
  * `jjf10_v2_sdcyr` = `CWServ.ph_jjf10_v2_sdcyr`（ctl **26**，基金-历史报告期列表，
    实测 **10 行 × 1 列** `T003`：`2025-12-31 / 2025-06-30 / 2024-12-31 …`，
    `params` 原样 `["", "510050", 1]`：第 2 槽**基金代码写字面量**、**不换 `@code@`**
    （`@code@` 是「6 位股票代码、默认 600519」，套基金槽会静默查错标的），第 1 槽空串=过滤位空、
    第 3 槽 `1` 是开关）。
  `ctl_map` 747 → **749**；`products` 482 → **484**。
- **门禁证据源同步**：`tools/catalog/05-接口目录.md` 新增「2026-11-20 第十二批补录（2 条）」；
  `接口维护总册.md` §2 的「估值」「其他」各 +1 → **524 条 = 484 表格 + 40 非表格通道**。
- **断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(484)、`test_core`/`test_catalog_cache`/
  `test_packaging` 的产品数、`test_ctlmap` 的 `total`(747→749)/`forms base`(733→735)/
  `None` 档公式(747→749)、`test_placeholder_guard` 的 `skipped`(236→238)。

#### 方法论判定（2026-11-20，**不改代码**）

本轮把 107 条「页面声明但台账没有」的命令名判到 93 条：**4 条出数、14 条回业务码（实存）、
75 条 connfail**。同批的对照组 `ph_zt_gbgd_zjc`（ctl 23）在 **89 次探测之后仍然正常回 12 行** ——
说明那 75 条 connfail **不是限流**，而是**这些名字在本 ctl 下服务端不认**。

**结论：剩下那批不该继续靠换参数猜，应该按族做 ctl 扫描（每族单条慢测）。**

### 登记落库·第九~十一批（2026-11-20：ctl 条目 + 3 条新产品 + 1 节 PB 文档）

> 这三批前面漏写了 CHANGELOG，这里合并补一节；逐批细节见提交说明与任务报告。

- **第九批（只在 `ctl_map` 登记 2 条，未进产品）**：`CWServ.ph_agf10_cw_zyzbxqy_djd`（ctl 31）、
  `CWServ.ph_agf10_zg_zjy`（ctl 23）—— 慢测 5 s 间隔回 `-1002 请求参数错误`（不是 104、不是掐连接）
  → 命令实存、参数待定；按最简形状 `{"ctl": …, "form": "base"}` 登记，**不写 params**，
  记在总册 §5.3 与 `05-接口目录.md` 的「附2」里。`ctl_map` 740 → 742。
- **第十批**：产品 `gbgd_bjp` = `CWServ.ph_zt_gbgd_bjp`（ctl 23，被举牌公告列表，
  实测 **48 行 × 8 列**），`params` 原样 `["00301", 0]`（子码 + 分页位，同族 `gbgdsy` 同形）；
  另在 `ctl_map` 登记 2 条参数待定的 `CWServ.ph_zt_gbgd_gfsg`(23) /
  `CWServ.ph_jjzt_dkzj_sx`(23)（均 `-1002`，只登记 ctl）。`products` 480 → 481、`ctl_map` 742 → 745。
- **第十一批**：产品 `jjf10_jjgk_xqy` = `CWServ.ph_jjf10_jjgk_xqy`（ctl 26，基金 F10 概况详情，
  `["jjda","510050"]` 实测 **1 行 × 34 列**；`["xrjjjl","510050"]` 实测 1 行 × 6 列 ——
  p1 是**子类型开关**、p2 是 6 位基金代码**字面量**，**不能**换成 `@code@`：`@code@` 的语义是
  「6 位股票代码，默认 600519」，套到基金槽位会**静默查错标的**（已写进
  `_meta.参数占位符` 的「反例·基金代码不是 @code@」）；另在 `ctl_map` 登记
  `CWServ.ph_jjf10_ccxqy`(26) —— 页面声明 `["cgfg",code,"",0,0]` / `["gpcwbh",code,"",0,0]`，
  两次实测**都是 connfail（不是 -1002）**，未定性，只登记 ctl。
  `products` 481 → 482、`ctl_map` 745 → 747。
- **同期文档**：`docs/VERIFICATION.md` 新增 §7.1「`pb_products`（40 条非表格通道）的唯一正确调法」
  （`args=None` 让它内部走 `args_for(cmd)`；把产品 params 当 args 传 → `TypeError: can't concat
  list to bytes`；自己拼帧 → `ProtocolError: 回包解不出一帧`；用 query 通道发 `HQServ.PB*` → 0 字节回包
  是走错门），README 只在 `call_cmd` 小节加一行指路。
- **断言同步**：这三批累计改 `tools/gate.py` 的 `EXPECT_PRODUCTS`(480→482)、
  `test_core`/`test_catalog_cache`/`test_packaging` 的产品数、`test_ctlmap` 的
  `total`(742→747)/`forms base`/`None` 档公式、`test_placeholder_guard` 的 `skipped`(231→236)。

### 登记落库·第七批（2026-11-20：财报业绩预告 1 条 + dead 再移出 1 条）

- **产品 479 → 480**：`gscb_yjpd` = `CWServ.ph_tdxdatacenter_gscb_yjpd`（ctl 35，
  财报-业绩预告·按行业统计，实测 **600 行 × 7 列**；首行
  `2026-09-30 / 半导体 / 881319 / X4001 / 72 / 1 / 1`）。`params` 原样 `["00102", 15]` ——
  `"00102"` 是子码、`15` 是数量/期数，同族 `gscb_stms`/`gscb_zzms`/`gscb_qzfx` 的子码也是字面量，
  **不是代码/日期槽，不换占位符**。domain 由 `domain_of()` 算得「财报」。
- **`dead` 38 → 37**：移出 `CWServ.ph_tdxdatacenter_ggxc_ggxczzfxc`（ctl 40）——干净复测
  （单条、5 s 间隔、2 轮，ctl 39/40/41 各试）结果**两轮完全一致**：ctl 39 → `-1002`、
  ctl 40 → `-1005`，说明命**已实现**、只是参数不对。其余 37 条一条未动。
- **`revived_cmds.json` 146 → 147**：该条 `evidence` 记
  「7615 实测 ctl39=-1002/ctl40=-1005，5s 间隔 2 轮一致（命令已实现，参数待定）」、`params: []`。
- **门禁证据源同步**：`tools/catalog/05-接口目录.md` 新增「2026-11-20 第七批补录（1 条）」；
  `接口维护总册.md` §2「财报」+1 → **520 条 = 480 表格 + 40 非表格通道**。
- **断言同步**：`test_ctlmap` 的 dead `38 → 37`（`None` 档公式同步为 `740-421-37-52`，
  `probe_ok` 仍 52 —— 该条没有 `probe_ok` 标记，移出后落 `None`）；`tools/gate.py` 的
  `EXPECT_PRODUCTS`(480)、`test_core`(1)、`test_catalog_cache`(3)、`test_packaging`(1)；
  README 生成块重算（产品索引 481 → 482 行）。`test_dead_cmds` 的夹具**无需更换**
  （`CWSearch.search` / `CWServ.app_zq_tdxdatacenter_gksccz` /
  `JJSServ.ph_datacenter_jjs_hsgt_v3_agbkxq` 三条都仍在 dead 档）。

### 登记落库·第六批（2026-11-20：从 dead 名单捞回 2 条新能力 + 文档文案校正）

- **产品 477 → 479**（+2，均为**无参命令**，`params` 就是 `[]`，不加任何占位符）：
  * `phbkf10_lhgjtf` = `CWServ.phbkf10_lhgjtf`（ctl 23，板块 F10 龙虎榜机构特方，实测 **60×2**，
    `N001`/`N002`）；
  * `queryRecommendedKeywords` = `DataAggregation.queryRecommendedKeywords`（ctl 41，推荐关键词，
    实测 **96×3**，TQL 信封带列名 `name`/`type`/`keyword`）。
  两条此前都被 `dead_cmds.json` 挡着、从未登记；2026-11-20 真机复核确认能出数后才捞回来。
- **`form` 处理同 `zttz_xzgn` 族**：`queryRecommendedKeywords` 的 body 实测是**裸数组**
  （`[]`），但 `ctl_map.form` 保持既有 `base` —— 发送路径由 `session` 的前缀规则裸发，
  `form_measured.json`（20 条冻结表）一条未动。
- **门禁证据源同步**：`tools/catalog/05-接口目录.md` 新增「2026-11-20 第六批补录（2 条）」；
  `接口维护总册.md` §2 补 2 条 → **519 条 = 479 表格 + 40 非表格通道**。
- **数量断言同步**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(479)、`test_core`(1)、
  `test_catalog_cache`(3)、`test_packaging`(1)；README 生成块重算（产品索引 479 → 481 行）。
- **文档文案校正（只改注释，不动逻辑）**：`client.py` 7 处、`_engine/ctlmap.py` 8 处 ——
  「184 条」→「**38 条**」、`dead` 语义改为「服务端无响应 / 连接被掐」、
  「包内只有 7 个 json」→「**8 个 json**」（并补上 `revived_cmds`）、
  `tier_for` 的 `probe_ok` 计数 44 → **52**、`ctl_map` 布尔标记 `probe_ok` 55 → **57**。
- **未登记（按你口径排除的 7 条 pending）**：`cgfx_gdzz_nscg` / `cgfx_jgzc_gn_ggzcmx`
  （回包只有 `param is error!`）、`lhb_sy_yzxq`（三列全空）、`sys_fn_jyr_sfjyr`（语义不明）、
  `HQServ.FXT` / `HQServ.SymbolFinder`（`ListHead` 有字段、`List` 空）、
  `SNS.queryUserViewpointPKStatistics`（社区域，按用户口径排除）。

### 台账修正·第二轮（2026-11-20：`dead` 名单 133 → 38，95 条「标注错误」清零）

> 性质仍是**修正台账**：`products.json` / `ctl_map.json` 本轮**一条未动**。

- **证据**：把剩余 133 条 dead 全部真发了一遍（`scratch/20261119/probe-results.jsonl`，
  tag `d1`/`d2`，及更早的 `b3`/`t5pri`/`t6o` 等）。结果 **95 条服务端有结构化响应**：
  `-1005 数据库执行失败`(48)、`-103 参数：xxx 为必须项`(16)、`-1` 业务报错(6)、
  `-110 用户未登录`(1)、`ErrorCode=0 空表`(14)、`ErrorCode=0 且确有数据行`(3)、
  `tql 数组响应`(2)、`{"msg": rpc 调用异常…}`(2)、以及 `60×2`/`96×3`/`1×6` 三条真出数的。
  这些都证明**命令已实现**，与台账写的「104 通讯错误 = 未实现」矛盾。
- **剩下 38 条保留**（`dead-keep-2.json`）：29 条 0 字节回包 + 9 条连接被掐 —— 确实判不了，
  **一条未动**（`checked_at` 仍 `2026-10-31`、`reason` 仍「本版本 App 未实现（实测 104 通讯错误）」）。
- **可追溯记录**：`catalog/revived_cmds.json` **51 → 146 条**（追加 95 条，原有 51 条一个字未改）；
  每条 `evidence` 写的是**该条的实际回包**（如「7615 实测 -1005 数据库执行失败（命令已实现，缺业务参数）」
  「7615 实测 ErrorCode=0 空表」「7615 实测 -103 参数：resId 为必须项」），`params` 用实测那次的值。
- **口径说明（重要）**：`not_in_app.json`（238 条）是 2026-10-31 的**静态快照**，**不是** 104 实测；
  当初把它当「未实现」证据整批灌进 `dead_cmds.json` 是口径错误的源头。
  `dead` 的正确语义应限于**「服务端无响应 / 连接被掐」**，凡服务端回了任何业务码
  （`-1`/`-103`/`-1005`/`-110`/`ErrorCode=0` 空表……）的都不该进这份名单。
- **不变量核对**：这 95 条**没有一条**是 `products`/`pb_products` 的产品，所以「dead 档不含
  `get()` 可达产品命令」仍然成立；保留的 38 条里有 1 条是 `pb_products` 的 raw 通道
  （`CWSearch.search` → `cwsearch`，不走 `get()`），不影响该不变量。
- **断言同步**：`test_ctlmap` 的 dead `133 → 38`、probe_ok `49 → 52`（又有 3 条原本被 dead 遮住）、
  `None` 档公式 `740-421-38-52`、证据文件形状描述；`test_dead_cmds` 的模块 docstring 与
  **夹具样本再换一次**（上一版 `CWServ.app_keyboard_xsb` 也在本批复活，改为
  `CWServ.app_zq_tdxdatacenter_gksccz`）—— 判据逻辑一字未改。
- **已知文案滞后（按红线未改代码）**：`tdxdata/client.py` 与 `tdxdata/_engine/ctlmap.py` 的
  docstring 仍写「184 条」；`ctlmap.py` 模块 docstring 仍写「包内只有 7 个 json」（实为 8 个）。

### 台账修正（2026-11-20：`dead` 名单 184 → 133，51 条「误判死」清零）

> 性质是**修正台账**，不是加产品：`products.json` / `ctl_map.json` 本轮一条未动。

- **问题**：`tdxdata/_engine/catalog/dead_cmds.json` 的 184 条全是 2026-10-31 的负证据快照，
  已过期。7615 真机实测（`ErrorCode=0` 且 `rows>0`）证明其中 **51 条现在能出数**，而且
  **其中 50 条本来就是 `products.json` 里的产品** —— 于是 `Client().get("cylv2_ag_sy")`
  之类会在**发请求之前**就被 dead 闸拦成 `NotSupportedError`，用户看到「本版本未实现」，
  其实数据是有的。刚登记的 `cylv2_{ag,hk,mg}_sy` 三条就是踩在这个坑上暴露的。
- **根因（推测，未深挖）**：2026-10-31 那轮探测撞上服务端限流 / 掐连接，把「没连上」
  记成了「104 通讯错误 = 本版本 App 未实现」。
- **修法**：只删这 51 个 key（184 → **133**），其余 133 条**一条未动**
  （`checked_at` 仍 `2026-10-31`、`reason` 仍「本版本 App 未实现（实测 104 通讯错误）」）。
  **不引入 `alive: true` 之类标记**，保持「在册 = dead」的单一语义。
- **可追溯记录**：新增 `tdxdata/_engine/catalog/revived_cmds.json`（**51 条**），
  结构 `{cmd: {"revived_at": "2026-11-20", "evidence": "7615 实测 <rows>×<cols>（见
  scratch/20261119/verified-ledger.json）", "params": [...]}}`；`package-data` 的
  `_engine/catalog/*.json` 通配已覆盖，**随包发布**（catalog 内 json 由 7 个变 8 个）。
- **断言同步**：`test_ctlmap` 的 dead `184 → 133`、probe_ok `46 → 49`
  （3 条原本被 dead 档遮住的 `probe_ok` 露出：`JJSServ.ph_zt_bxzj_xq` / `JNLPSE.bkList` /
  `JNLPSE.yesterdayList`）、`None` 档公式 `740-421-133-49`、证据文件形状描述；
  `test_dead_cmds` 的 **3 条夹具样本**换成仍在 dead 档的同命名空间命令
  （`CWServ.app_keyboard_ag_v2` 与 `JJSServ.ph_zt_bxzj_ss` 已复活）—— 判据一字未改。
- **顺带结案**：本文件 2026-11-12 条目留下的「`bxzj_ss`/`bxzj_xq` 在 `dead_cmds.json`
  与 `ctl_map.json` 双记录矛盾、留真机复验定案」由本轮真机复验定案 —— 两条都已复活、移出 dead。
- **核对结论（只报不改）**：这 51 条与 `verified.json`（421 条）**无一重叠**，因此没有漏登记
  需要补；它们现在的 `tier_for` 是 `probe_ok`（3 条）或 `None`（48 条），dead 闸不再拦。
  若希望它们在 `tier_for` 里显示 `verified`，需要另做一轮「并入 verified.json」，
  会牵动 `test_ctlmap` 的 421 与 `stats()["verified_rows"]`，本轮按指示未做。
- **已知文案滞后（按红线未改代码）**：`tdxdata/client.py`（7 处）与
  `tdxdata/_engine/ctlmap.py`（4 处）的 docstring 仍写「184 条」；`ctlmap.py` 的模块
  docstring 仍写「包内只有 7 个 json」（实为 8 个）。代码逻辑未动，仅文档数字待后续同步。

### 登记落库·第三批（2026-11-20：产业链三市场首页 3 条）

- **产品 474 → 477**（+3，全部进 `products`）：`cylv2_ag_sy`（27×2）/`cylv2_hk_sy`（27×2）/
  `cylv2_mg_sy`（24×2），cmd 为 `CWServ.ph_tdxdatacenter_cylv2_{ag,hk,mg}_sy`，ctl 均 37，
  domain 由 `domain_of()` 算得「资金与筹码」（与同族 `cylv2_ag_cyljs`/`cylv2_qb_sy` 一致）。
- **params 原样 `["001", ""]`**：`"001"` 是市场码（001=全部），第二槽空串是**刻意的**
  （同族 `cylv2_qb_sy` 就是 `["001", ""]`）——不是代码槽也不是日期槽，**未换占位符**。
- **门禁证据源同步**：`tools/catalog/05-接口目录.md` 新增「2026-11-20 第三批补录（3 条）」；
  `接口维护总册.md` §2 补 3 条 → **517 条 = 477 表格 + 40 非表格通道**。
- **数量断言同步 6 处**：`tools/gate.py` 的 `EXPECT_PRODUCTS`(→477)、`test_core`(1)、
  `test_catalog_cache`(3)、`test_packaging`(1)；README 生成块重算（产品索引 476 → 479 行）。
- 核对结论（不改代码）：`products.json` 的 `tdxrb_*` 一批 domain 显示「龙虎榜与两融」是
  `domains._RULES` 里 `tdxrb` 规则的**机械命中**，全库 517 条逐条等于 `domain_of(cmd)`，
  **domain 仍全部由脚本算、没有手填**（`test_core::test_registered_domains_agree_with_domain_of` 守着）。

### 登记落库·第二轮（2026-11-20：t6 页面/插件实测补录 31 条）

> 依据：`F:\TDX\scratch\20261119\register-plan-2.json`（37 条候选）+
> `verified-ledger.json` / `probe-results.jsonl`（与该清单参数逐字匹配的那次 ok 探测回包）。
> 只登记真出了数的；**全程离线，未发任何请求**。

- **产品 443 → 474**（+31，全部进 `products`；`pb_products` 仍 40）：`kb_ag_v2` /
  `zxzx_gmgzx`·`zxzx_jhzx`·`zxzx_kx`·`zxzx_lmzx`·`zxzx_yb` / `zdsl_v2` /
  `slb_ggsy_scpm` / `cgfx_bgq_sdgd`·`cgfx_ss` / `cmfb_cmjz` / `cyl_clyss` /
  `ggxc_zglfy`·`ggxc_zjyxjl`·`ggxc_zsgfy` / `gzqh_cxpz` /
  `gzzc_hyxq_hygs`·`gzzc_hyxq_hynggbx`·`gzzc_ss`·`gzzc_zsxq_zsjj` /
  `jgdy_dyxq` / `jgpj_pjyc`·`jgpj_ycfz` / `xtld_xsbj` / `ybzx_xq_jg` / `kp_bxjj` /
  `lhb_xtyyb` / `hyrzrqmx` / `fn_jyr_v2` / `zttz_xzgn` / `zxfxCard`。
- **占位符只改 4 处**：`@code@` ← `zdsl_v2.p1/p2`（600519 ×2）、`xtld_xsbj.p1`（600519）；
  `#date#` ← `zdsl_v2.p4`（JS 里硬编码的 `20240610`，位置是日期槽，按 v1 `zdsl` 先例换）。
  板块码 881344/000110/880654、期货合约 IF2303、栏目子码、分页位、`{{searchText}}` 一律原样。
- **`DataAggregation.zttz_xzgn` 按「明确 resultset」进 `products`**：回包是
  `{"ResultSets":[{"ResultSetKey":"table0","Content":[…]}]}`（31 行 × 6 值，**无 `ColDes`**，
  所以 `cols=0`）。它**不是** `datas`/`ListHead` 那种非表格通道。
- **`HQServ.FXT` / `HQServ.SymbolFinder` 不入库**：两条都只拿到
  `{"ListHead":[…],"List":[]}`（`List` 为空，`rows=6/10` 其实是 `ListHead` 字段数），
  `SymbolFinder` 的参数还是前端模板 `{{searchText}}` —— 没有真数据，登记进去等于造产品。
- **门禁证据源同步**：`tools/catalog/05-接口目录.md` 新增「2026-11-20 补录（31 条）」小节；
  `接口维护总册.md` §2 补 31 条 → **514 条 = 474 表格 + 40 非表格通道**。
- **数量断言同步 6 处**：`test_core`(1)、`test_catalog_cache`(3)、`test_packaging`(1)
  + `tools/gate.py` 的 `EXPECT_PRODUCTS`；README 生成块重算（产品索引 445 → 476 行）。
  `ctl_map.json` 本轮**未改**（37 条命令的 ctl 本来就都在表里且一致），
  所以 `test_ctlmap` / `test_placeholder_guard` 的条数断言一个都不用动。
- **存疑未登记 6 条**：`cgfx_gdzz_nscg`、`cgfx_jgzc_gn_ggzcmx`（回包唯一列 `error_msg =
  "param is error!"`）、`ph_zt_lhb_sy_yzxq`（`Content` 三列全空/0，参数还是
  `@name@`/`#sbrq#`/`#sblx#`/`#code#` 占位符）、`sys_fn_jyr_sfjyr`（`[["","0"]]`，
  参数槽语义无证据；连续两轮维持不登记）、`HQServ.FXT`、`HQServ.SymbolFinder`。
- 附注：`DataAggregation.lhbsj`（365 行）**早已在库**（`lhbsj`，ctl 23，
  `["00103","",0,0,"",1,365]`），本轮核对一致，未重复登记。

### 登记落库（2026-11-19：抓包/页面实测补录 23 条 + 总册与门禁校准）

> 依据：`F:\TDX\scratch\20261119`（t1-pcap 抓包 77 条 + t2-h5 页面声明 + probe 复验台账
> `verified-ledger.json`）。只登记 `rows>0` 且参数形态讲得清的命令；`cols=0`
> （`datas`/`ListHead` 非表格形态）判非表格通道，落 `pb_products`。**全程离线，未发任何请求。**

- **门禁从「已红」变全绿**：316be82 把产品从 421 加到 424 时漏改 `tools/gate.py` 的
  `EXPECT_PRODUCTS`（第 3、10 条一直红），本轮按真实条数校准到 **443**，并同步
  `products.json` 的 `_meta.PRODUCTS`/`PB_PRODUCTS`。**判据阈值/正则一条未放宽**
  （`NO_CHANNEL_METHODS`、SKIP 白名单、docstring 100% 基线、离线扫描全不动）。
- **产品 424 → 443**：新增 19 条表格产品（`dstx_dzjy` / `gbgd_jgcc` / `kb_jj_v2` /
  `qhf10_cctj`·`qhf10_cjrq`·`qhf10_kctj`·`qhf10_zj`·`qhf10_zl_v2` / `cmfb_schl` /
  `qhlhb_ccjg` / `zttz_xqy2` / `zqf10_xggg` / `hsgtzt_v3_nxjj_bk` / `ggdbqmx` /
  `phbkf10_cylcyt` / `hkxgrl` / `getCardHotQues` / `getQuestionByName` / `hotStrategy`）。
- **非表格通道 36 → 40**：`tdxrb_bkf10_sy`（12×0）/ `phbkf10_cpbd`（243×0）/
  `pb_hq_nlp_jjqc`（5×0）/ `jjs_hsgtzt_v3_bsjj_gg`（8×0）。
- **占位符只改 6 处**（其余原样，理由逐条见任务报告）：`@code@` ← `dstx_dzjy.p2`(301132)、
  `gbgd_jgcc.p2`(002652)、`zqf10_xggg.p2`(123076)、`ggdbqmx.p2`(600519)；
  `#date#` ← `qhlhb_ccjg.p6`(20261029)、`hq_nlp_jjqc.date`(2026-11-18)。
  板块代码 `88x`、期货合约 `IF2611`、期货公司名、场景键 `jrsg`、分页位一律保留原值。
- **门禁证据源同步**：`tools/catalog/05-接口目录.md` 新增「2026-11-19 补录（23 条）」小节
  （gate_04 的 token 命中 + gate_05 的 ctl 行都吃这里）；`接口维护总册.md` §2 补 26 条
  （含上一批 3 条 `JJSServ` 漏登记）→ 483 条 = 443 表格 + 40 非表格通道，§5.2 加已登记注记、
  §5.3 移除已登记的 `keyborad_jj_v2`（74 → 73 条）。
- **ctl_map 740 条**（+1）：`CWServ.ph_zx_cjrl_new` ctl=23 —— 抓包帧内实名与台账名
  `CWServ.ph_zx_cjrl`(ctl 19) 不同，属名字变体而非同一命令 id；原条目保留不动。
- **数量断言同步 11 处**（逐条见报告）：`test_core`(2)、`test_catalog_cache`(4)、
  `test_packaging`(1)、`test_ctlmap`(3：739→740、forms base 725→726)、
  `test_placeholder_guard`(1：skipped 228→229)。README 由生成块重算（`data_domains`/
  `product_index`），产品索引 426 → 445 行。
- **存疑未登记 2 条**（不猜）：`CWServ.ph_tdxdatacenter_cgfx_gdzz_nscg`（回包唯一列是
  `error_msg = "param is error!"`）、`CWServ.sys_fn_jyr_sfjyr`（传 `""` 回 `[["","0"]]`，
  参数槽语义无证据）。

### 数据中心扩容（2026-11-12：手机落盘配置提取）

> 依据：APK 7.31 静态逆向 + 手机 root 直取落盘配置（`flutter/pages/*.json` 438 个声明式页面）。
> 方法与全量证据见笔记 42/44 号与仓库根 `接口维护总册.md`。

- **数据中心产品 421 → 424**：登记 3 条 `JJSServ` 全新命令（tdxdata 此前完全没有）：
  `bxzj_ss` / `bxzj_xq`（板下资金实时/详情，`JJSServ.ph_zt_bxzj_*`，ctl 23）与
  `jjsph_cyqbgp_cgbh`（券商持股变化，ctl 41，抓包实测 `probe_ok`）。ctl/params 均沿用
  `ctl_map.json` 实测值。domain 按 `domain_of()` 仲裁：板下资金两条归「涨停与题材」、
  券商持股归「其他」。数量断言 9 处同步（catalog_cache/core/packaging）。
- **README 校准**：产品数 421→424 全文同步、测试 badge 1762、新增
  「接口维护总册」小节（扩展命令先读总册：协议基础 / 457+3 接口总表 / PB 详解 /
  raw_args 实抓参数体 / 60 条页面 params 模板 / 待登记清单）。
- **已知争议（不阻塞）**：`bxzj_ss`/`bxzj_xq` 在 `dead_cmds.json`（2026-10-31 实测 104）
  与 `ctl_map.json`（抓包参数 `probe_ok=true`）双记录矛盾——按 `tier_for()` 现行约定判
  `dead`，留真机复验定案（同 2026-11-01 复验先例：7 条 dead 复活）。

### 性能与防错（2026-10-29 库体检后的六项修复）

> 依据：31 份抓包的实测复核 + `notes/17` 的问题总账。**没有一项是"感觉更快"**，每项都带判据与用例。

- **`get_quotes` 批量默认 20 → 100，上限 447（实测）**：945 个 `PBCombHQ` 请求中最大一次带
  **447 个码**、回包同样 447 行且完整；≥20 码的 188 个请求里 180 个回包行数 ≥ 请求数。
  旧默认 20 的依据「抓包只验证到 6 个」已被推翻。全市场 5400 只：270 次往返 → **13 次**。
  超过 447 抛 `ParamError`。测试 `tests/test_batch_ceiling.py`（15 例）。
- **缺码补发改成成批**：`1+N` → `1+ceil(N/batch)`；歧义码仍单发（`DEF-014` 不复活）。
- **空参数槽 fail-fast**：`["zxt", [], …]` 会被服务端判 `-1002`，现在发请求前抛 `ParamError`
  并给出改法（写 `""`）。判据：语料里「参数数组含空槽」只出现 2 次、两次都是 `-1002`；
  整数组为空的 `{"Params": []}` 不受影响。测试 `tests/test_param_slots.py`（12 例）。
- **`cache="auto"`：按命令的实测新鲜度逐条定 TTL**：新增 `tdxdata/caching.py` +
  `data/cache-ttl.json`（211 命令；131 可缓存 / 80 不缓存）。`ttl = clamp(滞后中位数/2, 1h, 30d)`，
  未登记命令 `default_ttl=0`。`TTLCache` / `auto_cache` / `ttl_for_cmd` / `default_ttl` /
  `CACHE_POLICY` 提到包根。**默认仍不缓存**。测试 `tests/test_caching_policy.py`（14 例）。
- **`mapping.apply` 热路径**：取值改走 `dict.get`（`Row.get` 每次多判一次 `isinstance(key,int)`），
  映射对提到行外。实测单表 140 → **114 µs**（−19%）、5000×30 大表 44 → **29 ms**（−34%），
  函数调用 278 万 → 136 万。
- **默认 gap 单一来源**：`Client(gap=…)` 默认改为 `pacer.BASE_GAP`（原来两处各写 2.2）。
- **默认日期不再闷头查旧数据**：`#date#` 默认值超 30 天未校准会 `RuntimeWarning`，
  新增 `tdxdata.set_default_date("YYYY-MM-DD")`。
- **公开方法类型注解 53% → 100%**（包声明 `py.typed` + `Typing :: Typed`）。
  回归闸门 `tests/test_default_date_and_annotations.py`。
- README 更正：`get_quotes` 的 batch 默认/上限；限流结论补「2026-10-29 复核未观察到限流」的边界（**常量未改**）。



### 修复

- **错位表（ColName 数 ≠ Content 行长）按名字读取会静默整行错位（挖掘轮 M8）**：
  语料 2529 条表里 **424 条（16.8%）** 列名数与行长不等，涉及 **70 个命令**，
  且是两种稳定形态 —— **尾部多**（`ph_bigdata_xtld_zdsl` 12 名 / 8 值：`EndDate`/
  `AdjustingFactor`/`fq` 等复权附加列行里没有值）与 **头部多**（`hq_nlp_zjlx` 21/17、
  `ph_agf10_cw_xjllb` 65/64：`ans/date/time/total_num`、`isjr` 是一次查询的元信息，
  不逐行重复）。`zip()` 只按前缀对齐，所以**头部多**的那种会把每个列名整体左移，
  用户读 `row["code"]` 拿到的是别的东西却毫无提示。
  - `Table.ragged` / `Table.is_ragged`（新，只读）：如实报出 `(列名数, 真实行长)`，
    正常表为 `None`，不参与 `repr`/比较、不进 `to_dict()`（序列化键集合不变）；
  - `provenance.notes` 自动多一条说明 + `extra["ragged_cols"]`（`client._ragged_note()`）；
  - `mapping._resolve_cols()` 新增 `server-prefix` / `server-suffix` 两个来源标记：
    只在**前缀窗口或后缀窗口唯一命中登记形状**时才对齐，歧义/无命中一律不猜；
  - `mapping.apply()` 的对齐窗口行改按**位置**取值（曾经按新列名 `r.get()` 绕回错位值）；
  - 新增第二条守卫（**只对登记过 `COL_GUARD` 的产品生效**）：登记形状逐位相等、
    但**行长更短** → `mapping_skipped="cols-guard-ragged"`，一列都不映射
    （反例 `ph_zt_lrzt_lrmx` 9 名 / 6 值：行首是日期，`N001` 却登记为
    `margin_balance_yuan`，旧守卫会把它塞进「融资余额」）。没登记形状的产品
    沿用 M3 结论（缺值在尾部、前缀映射成立，`tjcj` 有实证），不一刀切。
  - 验收：24 个「已登记但错位」产品中 **13 个**从「整表退化成 raw」变成正确映射
    （`zdsl`/`zdzq`/`hq_nlp_zjlx`/`xjllb`/`fin`/`lyb`/`zgyq`/`zyzbxq`/`zyzb`/`zxts5`/
    `hypm`/`zpggld`/`gscb`），其余 11 个仍 fail-closed。夹具 4 份真实回包字节 +
    `tests/test_ragged_table.py`（20 例）。证据：`reports/eval3/findings/M8-错位表与NLP家族.md`、
    `notes/12-错位表与NLP家族.md`。

### 命令目录与登记（catalog）

- **两条港股命令的参数改成可用的具体值（`4157196`）**：`HSI` → `00700`、`#dateTime#` → `#date#`。
  原来这两个值在请求里不成立（`#dateTime#` 没有任何代码替它填值，`HSI` 也不是可查询的标的码），
  改成具体可用的值后按现有参数模板发就能出数据。
- **54 条命令补上可用参数并验证出数据，新增 `probe_ok` 分档（`b7845cd`）**：这些命令的模板参数
  取不到数据，逐条换成实测能出数的值；同时在 `ctl_map.json` 里新增 `probe_ok` 标记
  （`probe_ok=true`），供「已实测 / 探针可用 / 实机未实现」的三档状态判定使用。
- **20 条 ctl 按实机 7.29 线上值修正，66 条标记已验证（`aeeed0d`）**：这 20 条的 `ctl`
  与实机 7.29 线上抓到的值不一致，按线上值改正（ctl 错一个字节服务端就回空包，必须取实测值）；
  另有 66 条补上 `verified` 标记，以实测回包为据。
- **修正 `DataAggregation.queryCardInfo` 的 `ctl`（30 → 31，与 `ctl_map.json` 一致，2026-10-31）**：
  产品表 `tdxdata/data/products.json` 写的是 30、命令目录 `tdxdata/_engine/catalog/ctl_map.json`
  写的是 31，两表冲突 1 条。以实测为准取 31 —— `F:\TDX\raw\catalog\b2_0.jsonl` 第 210 行是
  正响应 `{"name": "DataAggregation.queryCardInfo", "ctl": 31, "kind": "POS_BIN", "len": 2334}`，
  `ctl_unified.json` 该命令记为 `{"ctl": 31, "src": "capture"}`；`README.md` 的 `product_index`
  生成块按 `_docgen.product_index_table()` 重渲染同步（只有这一格变）。
  `products.json` 与 `tools/catalog/05-接口目录.md` 同步由 30 改为 31（判据：
  `raw/catalog/b2_0.jsonl:210` 抓包正响应 ctl=31、`ctl_unified.json` src=capture）；
  该 md 的上游 `raw/catalog/iface_catalog.json` 仍为 30，重新生成会回退，已上报 Lead。
  ⚠️ 顺带说明 `tools/gate.py` 第 5 条改前绿的原因：它比的就是这份 md，
  **products.json 与 md 一起错**，两个错值互相印证 —— 这类“只比半张表”的盲区由下面的用例补上。
  新增 `tests/test_registry_consistency.py`：断言产品表与命令目录的 `ctl` **逐条一致**、
  且每条产品的 `cmd` 都能在目录里查到。
- **`CWServ.tzx_filedown` 请求体改为裸发（抓包原文重放命中 47 行 × 8 列，2026-10-31）**：
  抓包体 `{"filename":"bi/list/func_zdht101_1.jsn","format":"1"}` 是**裸对象**（没有 `Params`
  包裹），按原文重放实测拿到 **47 行 × 8 列**（`verified_working.json` 记
  `{"rows":47,"cols":8,"via":"args_hex"}`；`via="args_hex"` 的含义是
  `bytes.fromhex(entry["args_hex"])` **原样发出**，且只有 `rows>0` 才记账）。
  它的 `body_form` 字段记的是 `base`，但那是**同义反复、不算观测**：
  `merge_fills.py` 里 `body_form = w.get("form")`，而 `w["form"]` 取自 `ctl_map` 的
  `form` 字段 —— 等于拿目录的猜测去"印证"目录。随之 `catalog/form_measured.json`
  **19 → 20 条**，收录门槛新增"**抓包原文重放命中**"这一等价证据
  （① 双源一致 19 条 + ② 重放命中 1 条），`session.body_of` 对这条命令的行为由
  `{"Params": …}` 改为裸发（`tests/test_form_consistency.py` 冻结）。

### 真机复验（2026-11-01）

> 判据来源：`python tools/verify_pending.py --run`（**78 次请求** = A 12×2 + B 47 + C 7；4 台服务器
> 7615 全通、12–17ms），再逐条 `get(..., allow_dead=True)` 二次复验。退出码 **2** 属设计内行为
> （4 条探测被限流、走 `ERROR` 分支），**不是**数据结论。下面每个数字都能用这两条复跑出来。

- **C 类：7 条 `dead` 产品命令全部复活 —— `dead_cmds.json` 191 → 184 条、`verified.json` 414 → 421 条**：
  `not_in_app.json` 那份负证据对这 7 条已过期。**用户可见后果**：这 7 个产品此前 `get()` 直接抛
  `NotSupportedError`（本地就拦、一个字节都不发），现在正常返回数据 —— 本次改造里用户
  **能直接感知**到的最大一处。

  | 产品 | 命令 | 行 | 列 |
  |---|---|---|---|
  | `zcjj` | `CWServ.ph_jjzt_zcjj` | 4310 | 7 |
  | `xg_xgjx` | `CWServ.ph_zt_xg_xgjx` | 10 | 8 |
  | `queryRandom` | `DataAggregation.queryRandom` | 2 | 20 |
  | `jjs_jgxq` | `JJSServ.ph_datacenter_jjs_hsgt_v3_jgxq` | 1 | 2 |
  | `north_jg` | `JJSServ.ph_datacenter_jjs_hsgtzt_v3_bsjj_jg` | 8 | 2 |
  | `bxzj_sy_bkbd` | `JJSServ.ph_zt_bxzj_sy_bkbd` | 1 | 1 |
  | `bxzj_sy_jgbd` | `JJSServ.ph_zt_bxzj_sy_jgbd` | 1 | 1 |

- **A 类：12 条 `call` 形态命令结算成三档**：
  - **10 条两种形态都能出数**（带 `CallName` 与不带，行数都 > 0）→ 服务端两种都收，
    前缀兜底发 `{"Params": …}` **无害，不改**；
  - **1 条 `SNS.queryHotTopicTagList`：不带 `CallName`（base）4 行、带 `CallName`（call）0 行**
    → 目录里记的 `form: "call"` 是**错的**，已把 `ctl_map.json` 该命令改为 `base`
    （运行时本来就按 base 发，**只改元数据**）；
  - **1 条 `SNS.query_Recommend`：两种形态都是 0 行**（模板参数是 `[]`，疑似需要参数）→
    **留待后续**，不据此改形态。

- **B 类：47 条 `not_in_app ∧ rows>0` 冲突里，43 条现在重发仍能出行**（最多 **245 行**）→
  保持 `verified` 正确，`not_in_app.json` 的负证据按作废处理；**4 条探测时被限流**
  （`DataAggregation.lhbsj` / `queryZST` / `zttz_jhqz` / `zttz_xzgn2`）→ **一条数据都没改**，
  待更大间隔复验（库内间隔已升到 **12s**）。

- **另有两处"改了就对"的现场确认**：
  - `CWServ.tzx_filedown` 改裸发后真机 **47 行 × 8 列**（列名如 `$ZQDM` / `$SC` / `zbrq` /
    `htje` / `htzb` / `fjcxsy` 等）—— 抓包重放那份证据成立；
  - `get("queryCardInfo")` 真机出数（**4 行 × 4 列**）—— `ctl` 由 30 改 31 的结论成立。

---

## [0.3.0] — 2026-10-28

> ⚠️ **本次含 4 项破坏性变更**：`meta` 字典 → `Provenance`、`vol` 单位统一、非价格序列拒绝、
> `concurrency` 参数移除。**升级前先读文末「迁移指南」** —— 旧代码该改哪一行都在那张表里
> （表由 `tdxdata.MIGRATIONS` 渲染，与代码同源）。

### 新增

- **宏观域 typed 层 `c.macro.*`（PROD-003）**：`products.json` 里 29 个宏观产品切成
  **18 个 typed（44 个模式）+ 11 个明确 unavailable**。每个模式一条登记：请求参数模板、
  期望列清单（ColDes 顺序）、列名映射、单位、**证据**（哪条算式、命中率多少）。列义**不靠文档**，
  靠语料回包里逐行算得出来的关系（例：`czsz` 的「增减额」= 本期−上一行 17/17，文档写的「同比」
  被 0/10 否证）。`c.macro.gdp()` / `fiscal()` / `calendar()` / `holidays()` / `prosperity()` /
  `prices()` / `bank()` / `investment()` / `employment()` / `income()` / `industry()` /
  `output()` / `retail()` / `us_gdp()` / `us_rate()` / `us_money()` / `us_prices()` /
  `us_balance()`，统一 `mode=`；另有 `fetch()` / `modes()` / `products()` 三条自省。
  **守卫是 fail-closed**：运行时列清单与登记 layout 不是逐位相等就一列都不映射
  （`provenance.extra["macro_guard"]` 说明原因）。语料覆盖不到的 11 个产品抛
  `NotSupportedError` 并说清「没有回包可证列义」—— **不猜**。证据链见
  `notes/11-宏观域列语义与typed映射.md`、`tests/fixtures/macro/`（47 份真实回包字节）。
- **`c.master` 证券主数据（PROD-001）**：`snapshot()`（`get_universe` 聚合 + 进程缓存 + 边界声明）、
  `resolve(code)`（两层防猜：5 位先拒、未命中不退前缀推断）、`search(name_like=)`；
  309 条服务端真值 100% 命中（北交 2 条按口径如实豁免）。
- **`c.calendar` 交易日历（PROD-002）**：`is_trading_day` / `next` / `prev` / `range`。
  事实源两路、**不维护节假日表**（单点=999999 日线起步窗、区间=880005 的 `date` 列）；
  `None ≠ False`（取不到就说取不到）。`Client._prev_trade_date` 收编为单行委托。
- **`tdxdata.invariants.validate(container)`（批次 E）**：§6.5 六条恒等式纯函数检查器
  （ohlc / amount≈vol×100×close / breadth_total / minute_points / minute_volume_sum / pre_close 跨通道）。
  **闸门不自动开**（性能取舍，有源码断言钉住）。
- **`tdxdata.deprecated()` 弃用机制 + `tdxdata.__version_info__`（ENG-008）**：
  统一消息格式（旧名 / since / 替代品 / 计划移除版本）、每进程同一处只提醒一次、
  `stacklevel` 指到调用方；`MIGRATIONS` 登记已生效的破坏性变更并可直接渲染迁移表。
- **`products.json` 进程级只读缓存（ENG-014）**：10 个 `Client` 只读 1 次盘（77 KB / ~1.5 ms/实例）；
  两个规格字典改为**共享只读**（文档已声明不许原地改）。
- **`indicator.py` 5 个确定性数学指标**：`hv`（滚动年化历史波动率）、`momentum`（n 期动量）、
  `sharpe`（滚动年化夏普）、`max_drawdown`（滚动最大回撤）、`beta`（对基准的滚动 OLS 斜率）。
  契约与既有 6 指标一致：输出长度 ≡ 输入长度、不足周期填 `None`、纯标准库无网络。
  `get_indicators` 可点名使用（默认输出列逐列不变）；`beta` 需两条序列，直接调
  `tdxdata.indicator.beta(个股bars, 基准bars, n)`。
- **`Client.get_market_breadth(view="summary"|"minute")`** — **实时涨跌家数**（`HQServ.PBSdstat`，
  ctl `0x11`）。`summary` 恰好 5 列：`up_count`/`down_count`/`flat_count`/`limit_up_count`/
  `limit_down_count`（抓包回放实测 `1637/3775/160/35/15`，自校验 `up+down+flat = 5572` = 当日
  有价证券总数）；`minute` 为逐分钟序列，语义未定的 10 个 `uint32` 只进 `row["raw"]["u32"]`。
  ⚠️ 与 `get_market_stat("updown")` **不同**：后者是历史近 30 个交易日，本条是**实时快照**
  （回包无日期字段 → `meta.as_of=None` 且必带 `as_of_note`）。
- **`Client.get_intraday_samples(symbols_, count=None)`** — **多代码当日分时点位**（`HQServ.PBSample`，
  ctl `0x11`）。列 `code`/`market`/`total_points`/`pre_close`/`n_points`/`points`（`points` 是 list，
  不摊成 `f0..fN`）。语义已锚定：`n_points(field7) ≡ len(points)` **逐点非抽样**（25/25 帧），
  `points[0]` 为 09:30 首点，`pre_close` ↔ `PBCombHQ.CLOSE`（**昨收**）。实证范围仅指数 `999999`，
  个股未复核 → docstring 与 `meta["note"]` 标实验性；`count` 只是本地截尾。
- **`FIELD_MAP` 扩到 52 键 / 296 条列映射**：宏观域 5 + 基金与 ETF 域 11 + 本轮新增 5 个
  （`hq_nlp_zjlx` 12 列、`lrmx` 9、`north` 7、`zdsl` 7、`zdzq` 7），全部只映射
  **有实测证据**的列（每条带文档/日期/样本首行出处 + 恒等式）；语义未定的列一律留在 `raw`
  （宁可少映射，不许错映射）。`COL_GUARD` 由 4 条扩到 **35 条**（+1 条 `COL_GUARD_MORE`），
  守卫清单一律取**真实列形状**，不手写模板。测试见 `tests/test_mapping_products.py`（103 例）。
- **`Client.get(..., mapped=True)`**：选开的列义语义层 —— 已登记列义的产品返回标准字段 +
  逐行 `raw`（原值一个不丢）；未登记的产品抛 `ValueError`。默认 `False`，`get()` 的原始列
  契约一个字节都不变。

### 变更（破坏性）

| 版本 | 变了什么 | 旧代码怎么改 | 为什么 |
|---|---|---|---|
| `0.3.0` | `Table`/容器的 `meta` 字典**公开面移除**，改为 `Provenance` 一等字段（`as_of` / `status` / `fetched_at` / `elapsed` / `cmd` / `clock` / `source` / `extra`） | `t.meta["as_of"]` → `t.as_of`；`t.meta["status"]` → `t.status`；`t.meta["source"]["host"]` → `t.provenance.source["host"]`；未登记的键一律在 `t.provenance.extra`（**不保证**存在，读时要 `.get`） | ARCH-002：`meta` 是自由字典，键名漂移无法被类型检查/黄金样本钉住；改成 dataclass 字段后「哪些键必须存在」由代码表达，缺键在构造期就报错 |
| `0.2.0` | `vol` 对外统一为**手**（此前日线/分钟线的股票与 ETF 是「股」） | 旧版拿到的「股」数值 ÷100 即手；需要服务端原值时读 `raw["Volume"]`（**原单位，别直接参与计算**） | 同库四类容器（Bar/Quote/MinutePoint/Tick）单位必须一致，否则「合计成交量」这类跨容器运算会静默差 100 倍 |
| `0.3.0` | `get_bars()` **拒绝**非价格序列（`880005` 涨跌家数、`880006` 停板家数等），抛 `NotSupportedError`（旧版照发，回来的 OHLC 是四个家数） | `c.get_bars("880005")` → `c.get_breadth("880005")`（列名 `up_count`/`down_count`/…）；判断某代码是否属于这类序列用 `tdxdata.is_non_price(code)` | 把家数当价格算，任何技术指标都会给出**看起来正常但完全错**的值 —— 这是本项目最贵的一类静默错误（见 `series_kinds.py` 模块文档） |
| `0.3.0` | `Client(concurrency=2..4)` **参数已移除**（现在传它会 `TypeError`） | 串行取数；要多标的请自己 `for` 遍历或 `AsyncClient`（同一根连接仍受进程级节流约束） | 实测 4 lane：头 5 秒即被服务端重置，175 秒 0 次成功、3 台服务器进冷却；串行 68.64 s 全部成功。功能是**删掉**的，不是修好的 |

> 上表由 `tdxdata.migration_table()` 从 `tdxdata.MIGRATIONS` 渲染 —— 改迁移说明请改代码，
> 不要只改这张表（否则下一个版本又会出现「文档说 A、代码做 B」）。

### 内部架构（不影响调用方，但解释为什么有些行为变了）

- **ARCH-001 `Transport` Protocol**（`_engine/transport.py`）：`SessionTransport` / `PBTransport`，
  传输层只允许抛 4 类传输异常 → 断网时**全部公开方法**抛的都是 `TdxError` 子类
  （不再有裸 `ConnectionRefusedError` / `binascii.Error`）。
- **ARCH-003 `Client._fetch()` 统一取数管道**：cache → pace → transport+retry/switch → codec →
  建容器 → 盖 Provenance → 日志，全在一个地方；样板收敛后 `timeliness()` 等零覆盖方法清零。

### 修复

- **`decode_any` 解压无上限（DEF-B4-02 / SEC-2，zip bomb）**：`zlib.decompress(blob)` 的输出大小
  完全由回包决定 —— 800 KB 的压缩包可以解出 80 MiB（实测压缩比 103:1）。修法分两层：
  ① **`_engine/zliblimit.py` 单一实现** `inflate_limited()`（`decompressobj().decompress(data, cap+1)`，
  只多要 1 字节判超限，全程内存 ≈ 上限+1；上限 `MAX_DECOMPRESS = 64 MiB`，真实帧解压后仅几十 KB，
  3 个数量级余量）；② **四条通路全部改走它**：`pb_api.decode_any`、`datacenter.unwrap_frames`、
  `datacenter._try_zlib`、`hq_extra.peel`。超限抛 `ProtocolError` 并**显式重抛**（旧写法
  `except Exception` 全吞，正是炸弹变静默的根因）；「首字节 0x78 实则不是 zlib」仍走原有降级探测。
  判据：`tests/test_zlib_limits.py`（逐通路点火 + 一条**静态扫描**：全包除 `zliblimit.py` 外
  再出现 `zlib.decompress` / `decompressobj()` 就红）。
- **`decode_json` 的编码启发式随字符串长度翻转（DEF-012）**：旧打分"凡是汉字 +3"，
  而 UTF-8 汉字按 GBK 解会**变成更多罕用汉字**（`上证指数` → `涓婅瘉鎸囨暟`，6×3 > 4×3），
  于是"短串碰巧对、长串一定错"（一个 JSON 里汉字越多越容易整段变乱码）。现在汉字分级权重：
  **GB2312 常用字 +3 / 罕用字 −1**（6763 字表懒构造）—— 真简体中文几乎全落在表内，乱码大多不在。
  GBK→UTF-8 方向（`元` → 亚美尼亚 `աԪ`）的扣分照旧。判据：`tests/test_decode_encoding.py`（14 例，
  含两个方向 × 9 个真实列名/取值）。
- **`get_quotes` 按裸 code 去重（DEF-014）**：回包 `COMBHQ_COLS` 里**没有 Setcode 列**，
  所以 `got[row[0]] = row` 会让"沪 000001"与"深 000001"互相覆盖 —— 用户要两只完全不同的标的，
  回来的是**同一行出现两次**且不报错。修法：跨市场同码不进批量（批量里无法归属），
  逐个 `(market, code)` 单发并按**对**归档；其余码仍一次批量（行为与旧版一字不差）。
  判据：`tests/test_quotes_dedup_and_varint.py`（两次单发、两行取值必须不同、普通请求仍只发一次包）。
- **`pb.write_varint` 对负数死循环（DEF-047）**：`val >>= 7` 是算术右移，`-1 >> 7 == -1` →
  `while True` **不返回**（一个负字段就能挂死编码线程）。现在按 protobuf 语义把负值编成
  **64 位补码 10 字节**（`-1` → `ff…ff 01`），超 64 位范围抛 `ValueError`；`read_varint` 往返一致。
- **`Table`/`Row`/`Dataset` 的 `repr` 全量 dump（DEF-022）**：5000 行表的 `repr()` 是**单行 42 万字符**。
  现在只给**摘要**（行数/列数/前 3 行/`…(+N more rows)`），`Row` 最多 6 个键值 + 400 字符、
  `Table`/`Dataset` 硬上限 2000 字符；自引用（`row["x"]=row`）不再 `RecursionError`。
  `to_dicts()` / `shape` / `cols` / `to_json()` 语义一个字节未动。
- **`hq_extra.parse_rowtable` 丢整表（数据丢失）**：`field3` 列名块可能出现两次（首非空 + 末尾空
  占位），旧实现取**最后一个** → 列名被顶成 `[]`，`cap_1023_183457.pcap` msgid=150 的 **77 行
  整表消失**。现改为**取第一个非空列名块**；多个非空且内容不同则抛 `NotSupportedError`（不静默挑）。
  全量 1496 帧里"多个 field3"仅此 1 帧、"多个非空且不同"0 次 → 零回归。
- **`hq_extra._cells` 崩溃**：`wt==5` 的字节长度 ≠ 4 时 `struct.unpack` 抛 `struct.error`；
  现按长度判断，非 4 字节回 hex（**刻意不跳过**——跳过会让后面所有列左移一位）。
- **`hq_extra.parse_ticks` 静默产出垃圾**：缺 `field7` 时旧实现**回落到硬编码 `TICKEX_COLS`**，
  对 `PBHQInfo`/`PBSample` 返回"字段名正常、值是二进制垃圾"，对 `PBZST` 出现列值互换。
  现改为**认不出列名就返回空**（列名判据：≥60% 含字母），`PBTickEx` 24/24 真实帧逐字节不变。
- **`hq_extra.parse_samples` 跨命令错配**：拆成 `parse_samples_more`（只认顶层 `field1`）与
  `parse_sample_single`（顶层 `field8`、无 `field1`），`parse_samples` 保留为分发器（零改动调用方）。
  `PBSampleMore` 257/257 帧结果不变；`PBDeepWarn` 36/36 → `[]`（改前会产出假记录
  `{code:'002990', count:14435}`）。
- **能力注册表 forex 归因过时**（评审 §3.1）：`capabilities.py` 由「同期货：无通道」改为
  「**7615 主通道拿不到（证券表外）+ EX 7727 扩展通道服务端有、本库未接入**」
  （USDCNY 6.6746 等实测锚点，2026-10-22 快照，4 台 EX 服务器当时 2 台可用 —— 快照不是承诺），
  README 能力表标记块同步重生成。
- **README 已知限制**：新增 1 条（`qh_cdzl`/`qh_bkzs`/`qh_qhhy` 三个 `qh_` 周边产品是
  板块指数/研判类、**不是合约行情** + PC EX 7727 通道未接入现状），修正 item 10 的外汇半句；
  总条数 26 → 27，交叉引用同步。
- **域分类错位两处**（评审 §3.2）：`tfp_v2_kzz`/`tfp_v2_kzzxq`（停复牌-可转债）不再被
  `kzz` 兜底规则卷进「新股与再融资」（tfp 全家族统一「其他」）；限售解禁 `xjjj`
  （`ph_zt_tlsq_wxjg`）从「涨停与题材」归「新股与再融资」。新增「注册域 == domain_of(cmd)」
  421 条全量一致性门禁。

### 门禁 / 测试

- **跨日缺陷修复**（2026-10-28 实测）：`test_timeliness` 两个用例与黄金回放的时钟来源，
  在录制日之后回放会由 `hybrid` 降级 `local`（本机日期 ≠ 录制日）。修法是**冻结"本机日期"
  到样本录制当天**（用例注入场景日 / 回放时钟按样本 `fetched_at` 冻结）—— 严格比对一个字
  未放宽（关掉冻结立即复红，已做 mutation 验证）。
- 新增测试：`tests/test_get_mapped.py`（5 例）、`tests/test_mapping_products.py`（26 例）、
  `tests/test_indicator.py` +10 例、`tests/test_capabilities.py` +1 例、`tests/test_core.py` +1 例。
- **抓包挖掘轮的测试增量**：`tests/test_hq_extra.py` +21 例（`field3` 双块 / 短 fixed32 /
  `parse_ticks` 不回落 / `PBZST` 列值互换判据 / `parse_samples` 两命令互斥 等，全部合成字节、
  零抓包依赖）、`tests/test_mapping_products.py` 74 → 103 例、新增
  `tests/test_pb_breadth.py`（24 例）+ `tests/test_pb_sample.py`（27 例）。
  全量 **928 passed / 0 failed**；`golden_runner.py check` PASS（27 份样本、差异 0）；
  `_dev/check.py` 通过 9 / 失败 0 / 跳过 1。

### 工程化（批次 E）

- **门禁入仓（ENG-002）**：`tools/gate.py`（原 `_dev/check.py` 在 git 之外，干净 clone 跑不了）；
  现 **10 条 → 11 条**：新增「公开面 docstring 覆盖率」门禁，`SKIP_WHITELIST = {8}`（真机冒烟）。
- **CI（ENG-001）**：`.github/workflows/ci.yml`，Python 3.10–3.14 × {ubuntu, windows}，
  `pytest -m "not online"` + `ruff` + `pip wheel`。
- **测试离线铁律（门禁第 7 条）**：`tests/` 不许出现 `Client(` / `Session(` / `AsyncClient(`
  字面量；白名单逐条给「零建连」证据，并在输出里打印每条放行理由。
- **`except: pass` 20 → 4（ENG-005）**：AST 复扫亲验；15 处补 `logger.debug(exc_info=True)`，
  剩下的收窄保留并在注释里钉死理由。
- **日志骨架（ENG-006）**：`_logging.py`，`NullHandler` 默认零输出；`caplog` 逐类捕获 12 例。
- **版本单源（ENG-007）**：`_version.py`；`pyproject.toml` 走 `dynamic` + `attr`，双路读数必一致。
- **打包（ENG-010）**：`packages` 硬编码 3 名 → `find` + `include`（新增子包不会再静默漏进 wheel）。
- **文档（ENG-011/012/013）**：README 受生成块守护的行数占比 9% → **≥40%**（返回值/单位/复权等表
  改为代码生成 + 逐块比对）；公开面 docstring 覆盖率进 CI；`--doctest-modules` 全绿。

### 安全

- **新增 [`SECURITY.md`](SECURITY.md)（ENG-009）**：把"这个库的安全边界"写成可核对的文件而不是
  散落的注释 —— 明文 7615 / 硬编码 4 台服务器 / 无 TLS 无签名无校验的**信任模型**、敌手模型、
  「保证什么 / 不保证什么」两张表、可执行的自查命令，以及 5 条风险登记：
  SEC-1 握手模板内嵌真机指纹与票据（**只登记不修**，含处置建议）、SEC-2 解压上限（已修，四条通路）、
  SEC-3 节流退避误判、SEC-4 `host=` 的双重语义、SEC-5 `hosts=[...]` 尚不存在（roadmap）。
  红线写在最前面：**本库只保证"字段与协议一致"，不保证"数据是真值"**。

### 当前基线（0.3.0 收尾）

| 判据 | 结果 |
|---|---|
| `python -m pytest -q` | **1509 passed**（0 failed） |
| `python tools\gate.py` | 通过 **10** / 失败 0 / 跳过 1（共 11 条） |
| `python tests\golden_runner.py check` | **PASS**（27 份样本、差异 0） |
| `python -m pytest --doctest-modules tdxdata -q` | 2 passed / 2 skipped（示例块） |

---


## [0.2.0] — 2026-10-27

> ⚠️ **本次含破坏性变更**：`vol` 单位统一为「手」。升级后数值可能与旧版差 100 倍。

### 新增

- **`get_ticks(symbol, count=200)`** — 逐笔成交。自动翻页、按时间升序、去重。
  返回 `Tick(price, vol, time, raw)`；`vol` 单位为手。
- `get_quotes()` 增加**成交量 / 成交额**两列（`vol`、`amount`）。
- `get_block_rows()` — 块数据按页取全（单页上限 100 行）。
- `get_board_stat()` — 板块成分统计（七列）。
- `get_samples()` — 批量抽样行情，`pre_close` 可信。

### 变更（破坏性）

- **`vol` 对外统一为「手」**：`Bar` / `Quote` / `MinutePoint` / `Tick` 四者同单位。
  - 日线、分钟线的股票与 ETF：服务端给「股」，库÷100
  - 周线、月线的手计价品种（转债/回购/指数/板块）：服务端已÷100，库×100 还原
  - **`Bar.vol` 类型为 `float | None`**
- **指数 / 板块的分钟线 `vol` 改为 `None`**：服务端该列是 `amount/100` 的派生值，
  不是成交量。原值仍在 `raw["Volume"]`。该品类日线 `vol` 不受影响。
- **`Tick.trade_count` / `Tick.bs_flag` 改为 `None`**：服务端没有这两个字段，
  旧版恒填 `0` / `2` 是编造值（`bs_flag=2` 会被误读成"卖"）。
  真实方向信息在 `raw["InOutFlag"]`（`0`/`1`），**语义尚未确定，故不映射**。

### 修复

- **`881xxx` 板块代码被误判为北交所**：导致 `get_quotes` / `get_bars` 取不到
  （报错还误导成"北交所请用 8xxxxx"）。现与前缀 `880xxx` 同属沪市板块指数。
- `Bar.vol` 缺失时默认 `0.0`，现为 `None`（未知 ≠ 0）。
- `server_time` 时分秒缺前导零（`94258` → `09:42:58`）。
- `get_market_page()` 默认列缺少成交额与成交量。
- 5 处冒烟断言写死了当时的行情数值，换日必红；改为结构性断言。

### 文档

- README 重写为使用者视角：怎么装、怎么用、能取什么、有哪些限制。
- 新增 [`docs/VERIFICATION.md`](docs/VERIFICATION.md)：单位判定、未定字段清单、交叉验算模板。
- 新增本文件。

---

## [0.1.0] — 2026-10-25

首个可用版本。

### 包含

- **K 线**：日 / 周 / 月 / 季 / 1·5·15·30·60 分钟，支持前复权 / 后复权 / 不复权
- **当日分时**：240 点，含均价
- **跨市场代码**：沪 / 深 / 创业板 / 科创 / 北交所 / B 股 / 可转债 / 逆回购 / 指数 / 板块指数
- **技术指标**：EMA、RSI 等（由 K 线派生，与 K 线逐行对齐）
- **涨跌停价**：按板块规则 + 交易所取整（主板 ±10%、双创 ±20%、北交所 ±30%、转债 ±20%）
- **数据中心 421 个产品**：龙虎榜、财报、资金流、分红融资、大盘统计等 17 个域
- **结构化接口**：F10、财务报表、分红融资、板块清单与成分股
- **限流自保护**：进程级匀速闸门 + 自适应退避 + 主机冷却 + 空闲重连
- **同步与异步**：`Client` / `AsyncClient`
- **可选本地缓存**：`TTLCache`，默认关闭

### 不支持（明确抛 `NotSupportedError`）

- 五档盘口（协议无买卖盘字段）
- 行业板块成分股（无"按板块代码取成分"通道）
- 年线 / 3 分钟线（服务端返回 0 行）
