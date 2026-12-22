# 数据可信度说明

> 这是一份**给你核对用的技术附录**。README 讲怎么用，本文讲「这些数字为什么可信」。
> 不看也不会影响使用。

---

## 1. 四条原则

| 原则 | 具体做法 |
|---|---|
| **不猜** | 服务端没给列名的字段，不编英文名，只用 `c3` / `f4` 这种位置名 |
| **拿不到给 `None`** | 绝不用 `0` 冒充"没有数据"（`vol=0.0` 曾经就是这么埋坑的） |
| **派生值不当真值** | 算出来的东西不伪造成原始数据（例：指数分钟线的 `vol`） |
| **每个结论要能对上两条通道** | 一条通道算出来的，必须能被另一条独立算出来 |

第 4 条是这个库最核心的质检手段。下面所有"已验证"都指**至少两条通道互相对上**。

---

## 2. 数据从哪来

`tdxdata` 直连通达信的公开行情服务器（TCP 7615），**不需要安装任何客户端、不需要账号、不需要 API Key**。

- 一条连接同时服务两类数据：**行情**（K 线 / 分时 / 逐笔 / 报价）与**数据中心**（421 个产品）
- 库自己管理连接复用、节流、断线重连
- 所有返回都是明文解析后的结构，不落地任何中间文件

> 具体命令名、编号、帧格式属于实现细节，库已封装；只有用 `Client.call()` 直连底层时才需要关心，
> 详见 §7。

---

## 3. 单位是怎么定的

`vol` 的原始单位随**品种 × 周期**变，这是最容易差 100 倍的地方。判定方法只有一个：
**用同一条记录内部的恒等式反推**，不靠猜、不用启发式。

```
金额 / 成交量              ≈ 收盘价   → 单位是「股」
金额 / (成交量 × 100)      ≈ 收盘价   → 单位是「手」
可转债：金额 / 成交量 / 收盘价 ≈ 10    → 1 手 = 10 张
逆回购：金额 / 成交量       = 1000.0   → 1 手 = 1000 元
```

**为什么不用"像不像收盘价"这种自动判断？**
指数和板块的"价格"是点位，与成交额没有价格关系，自动判断必然误判。所以库内用**代码段白名单**
显式分类（见 `client._vol_kind`），不猜。

### 两个特殊结论

**① 周线 / 月线的成交量，服务端统一除以了 100，与品种无关**

拿周线 `vol` 与"当周每日日线之和"比，五个品类全部是 `vol 比值 0.010 / amount 比值 1.000`。
对股票正好变成"手"，对本来就是手计价的品种（转债/回购/指数/板块）就变成"手/100"，
所以库对后者**乘回 100**。

**② 指数 / 板块的分钟线 `vol` 不是成交量**

```
999999 60m：vol = 2,865,168,384   amount = 286,516,871,168   amount/vol = 100.000（整数）
2,865,168,384 手 = 2.86 万亿股 / 单小时 —— 不可能
```

`amount/vol` 恰好等于 100，说明 `vol` 就是 `amount/100` 算出来的**派生值**。
库返回 `None`，原值仍在 `raw["Volume"]`。**该品类的日线 `vol` 是真值**，照常返回。

---

## 4. 未定字段清单（知道为什么不敢定）

这些字段库**只给位置名**（`c3`/`f4`/`N001`），原值完整保留在 `raw` 里。

| 位置 | 现象 | 为什么不给它编名字 |
|---|---|---|
| 块数据 `c3` 起 | 第 4 列起是价格量额类 | 疑似 现价/昨收/涨跌额/成交额，但顺序无法互证 |
| 抽样 `f1..fN` | **个数会变**（实测 9→11→13→15），`f0`=开盘 | 列序没有锚点，只有 `f0` 能对上；声明 60 与实际不符 |
| 板块统计 `Other` 列 | 量纲**随参数变化** | 同一列在不同视图下含义不同，无法归一 |
| 逐笔 `InOutFlag` | 值 `0` / `1` | 不知道哪个是买、哪个是卖 |
| 逐笔 `HKTTFlag` / `HKInOutFlag` | `0` / `\x01` | 疑与港股通有关，未证实 |
| 逐笔 `VolInStockDiff` | 多数等于本笔量 | 疑似"与上一笔的量差"，无强证据 |
| 数据中心 `N001…` | 服务端不返回中文表头 | 列名映射见 `docs/` 与产品自带说明 |

> 判断"能不能定名"的三个自检：
> ① 能不能被第二条通道证实？② 换个参数它会不会变？③ 它是真的还是派生的？
> 有一条过不去，就只能进 `raw`。

---

## 5. 交叉验算模板（你可以自己跑）

```python
import tdxdata

with tdxdata.Client() as c:
    bars = c.get_bars("600519", "day", 5)              # 日线
    q    = c.get_quotes(["600519"])[0]                 # 报价
    mins = c.get_minutes("600519")                     # 当日分时

    # ① 日线单位：金额 /(量×100) / 收盘 ≈ 1
    b = bars[-1]
    print(b.amount / (b.vol * 100) / b.close)          # ≈ 1.000

    # ② 报价与日线同单位：两者 vol 直接可比
    print(q.vol, b.vol)                                # 同一量级

    # ③ 分时 240 点合计 ≈ 当日总成交量
    print(sum(m.vol for m in mins), b.vol)             # 比值 ≈ 1.0

    # ④ 逐笔只是当日的一小段，远小于总量
    t = c.get_ticks("600519", count=100)
    print(sum(x.vol for x in t), b.vol)                # 比值远小于 1
```

四条都对上，说明「单位 / 口径 / 时间对齐」三件事同时成立。

**其它可复现的核对点**

| 核对 | 方法 | 期望 |
|---|---|---|
| 指数点位 | `get_bars("999999")[-1].close` 对比行情软件 | 同一数量级 |
| 板块代码族 | `get_bars("881007")` / `get_bars("880903")` | 都能取到（同属沪市板块指数） |
| 市场码推断 | `get_quotes(["900901","113054","204001","920207"])` | 沪B/沪转债/沪回购/北交所都能取 |
| 复权 | `Adjust.NONE` 与 `Adjust.QFQ` 最新一根 | 相同（历史才分叉） |

---

## 6. 已知口径差异（不是 bug）

| 项 | 说明 |
|---|---|
| 涨跌停家数 | **含北交所**（如 59 家）；不含是 55 家（与东方财富涨停池一致）。用前先确认口径 |
| 资金流净值 | 与东方财富"主力净额"算法不同，**不宜跨源比较** |
| 后复权绝对值 | 各软件基准不同，本库与通达信客户端一致；与东财差一个恒定倍数 |
| 分页枚举 | `PBMultiHQ` 按涨幅排序，盘中会漂移 —— **保证不重复，不保证不遗漏** |
| 板块统计 | 返回哪个板块由服务端决定（请求里没有板块代码），要指定板块请用 `get_board_members` |

---

## 7. 底层命令（仅 `Client.call()` 需要）

`call(cmd, ctl, params)` 允许直调底层命令。已封装的方法对应关系：

| 方法 | 底层命令 |
|---|---|
| `get_bars` / `get_minutes` | `HQServ.PBFXT` / `HQServ.PBZST` |
| `get_quotes` / `get_name` | `HQServ.PBCombHQ` / `HQServ.PBHQInfo` |
| `get_market_page` / `get_universe` | `HQServ.PBMultiHQ` |
| `get_ticks` | `HQServ.PBTickEx` |
| `get_block_data` / `get_block_rows` | `HQServ.PBXmlBlock` |
| `get_samples` | `HQServ.PBSampleMore` |
| `get_board_stat` | `HQServ.PBHYStat` |
| `get(产品名)` | `CWServ.*` / `DataAggregation.*`（480 个产品） |

`ctl` 是服务端的分发编号：**填错不会报错，只会回空包**。所以 `call()` 返回空表时，
先怀疑 `cmd` 与 `ctl` 不匹配，而不是"没有数据"。

> `HQServ.*` 直接传裸参数；`CWServ.*` / `JJSServ.*` / `DataAggregation.*` 要包一层
> `{"Params": …}`。

### 7.1 `pb_products`（50 条非表格通道）：唯一正确调法

`pb_products` 是 **protobuf / JSON 非表格通道**（`PBCombHQ` / `PBFXT` / `PBZST` / `PBTickEx` /
`PBMultiHQ` / `hq_nlp_*` / `JNLPSE.*` …），走 `tdxdata._engine.pb_api` 这条**独立通路**，不是产品层。

```python
# ✅ 唯一正确调法：args=None，让它内部走 args_for(cmd) 模板
from tdxdata._engine import pb_api
out = pb_api.call_pb("HQServ.PBCombHQ", 17)

# ❌ 把产品里的 params（list/dict）直接当 args 传 → TypeError: can't concat list to bytes
# ❌ 自己 pb_api.build(ctl, cmd, pb_api.args_for(cmd)) 再自己发 → ProtocolError: 回包解不出一帧
```

一句话一条：

1. **只能走 `pb_api.call_pb`，不能用 `Client().get()`**：`products()` 里不列这 40 条，
   `get("<pb key>")` 直接抛 `KeyError: 没有这个产品：<key>（用 products() 查看全部）`。
2. **返回形状两种**：表类（`kind=table`）→ `(列名列表, [行 dict])`；其它 → `decode_any` 的
   payload（`ResultSets` / `ListHead` / `datas` / TQL 信封）。
3. **实测样本（2026-11-20 真机）**：`PBFXT` 120 行、`PBZST` 240 行、`ZST` 330 行、
   `hq_nlp_index_indicator` 242 行、`JNLPSE.expandList` 100 行。
4. **常见误解**：用 **query 通道**（`{"Params": […]}`）发 `HQServ.PB*` 得到的是 **0 字节回包** ——
   这不是"命令坏了"、也不是"被限流"，是**走错门**（PB 帧要保留 `00 00` 分隔符、并走
   `datacenter._send` 那条通路）。

再补四条边界（同一条通路，别自己拼）：

- `args` 必须是 **bytes**：`args_for(cmd)` 返回的就是 bytes；`args=None` 时 `call_pb` 内部自动调它。
  `build()` 里 `args` 直接与 bytes 拼接，所以把 list/dict 当 args 传，报的就是
  `TypeError: can't concat list to bytes` / `can't concat dict to bytes`。
- `ctl` 不传时按 `pb_specs.json` 的候选依次试；该文件 14 个键里只有 **11 条**是命令规格
  （其余是「说明」/「约定」/「未打通」这类元信息块），而 `pb_products` 的 **40 条**是
  产品侧登记 —— 两张表不是一回事。
- **「答了但解不出」抛 `EmptyResult`（消息里点名 cmd），不再返回 `None`**；连不上 / 帧坏抛
  `ConnectionFailed` / `ProtocolError` —— 两种失败在文本上可区分（DEF-043）。
- `pb_api` 在 `tdxdata._engine` 下（**不在 `tdxdata.__all__`**），属内部通路，签名可能随版本调整；
  已封装好的高层方法（`get_bars` / `get_quotes` / `get_ticks` / `get_market_page` …）优先用它们。

---

## 8. 变更历史

破坏性变更与修正记录见 [`../CHANGELOG.md`](../CHANGELOG.md)。
## 9. v0.4：`unlock/unsolved-20261221` 分支的 45 条实测证据（摘要）

> 溯源原文：`research/unlocked/registry.json`（61 条 = 45 VERIFIED / 13 CHANNEL_OK / 3 DEAD，2026-12-21~22 真机实测）。
> 产品落点见 `docs/productization-mapping-v0.4.md`；本表只留「哪条命令、什么 ctl、凭什么」。

| 命令 | ctl | 实测证据（registry.evidence） | 结果摘要（registry.result） |
|---|---:|---|---|
| `CWServ.ph_agf10_cw_zyzbxqy` | 28 | 2026-12-21 call_raw ctl=28 出数 5×1; r7.json | 5行×1列 Tdate(2026-09-30..2025-09-30); 第1参为内部 jgid=gssh+代码(由 CWServ.ph_agf10_zxts ctl22 ["600519"] 取) |
| `CWServ.ph_agf10_gzfx` | 22 | 2026-12-21实测; 参数来自gap/datacenter.md+notes22 | 242行×2列估值日频序列(N002日期/N008 PE值); 注意base形态, 参数3位, 1Y/3Y×PE/PB可切; 笔记说的call形态其实是错的, base就能出 |
| `CWServ.ph_agf10_rdtc_bkztdb` | 29 | 2026-12-21 call_raw实测call形态; 参数来自notes/archive/gap/datacenter.md(明确call形态OK) | ★DEAD翻案: 用call形态(带CallName)实测出数23行×2列(t001序号/t002主题名,主题板块字典: 23海工装备/38光伏...); 换600583得32行; 之前判DEAD是因用base形态缺C… |
| `CWServ.ph_agf10_slsqy` | 23 | 2026-12-21实测; 批量参数模板扫出 | 1行×6列(N001日期/N002代码/N003贵州茅台/N004高风险/N005=15/N006报告期); A股F10风险/提示; 第1参直接传个股代码 |
| `CWServ.ph_jjf10_bxxqy` | 23 | 2026-12-21 call_raw ctl=23 出数 20×5; r3.json | 20行×5列(N001日期/N002单位净值/N003累计净值/N004涨跌/N005 lx) |
| `CWServ.ph_jjf10_ccxqy` | 23 | 2026-12-21 call_raw ctl=23 出数 10×6; r6.json | 10行×6列(占比/市值/报告期); ★ctl 勘误 26→23(26 实测 connfail, 23 出数) |
| `CWServ.ph_jjf10_cwxqy` | 23 | 2026-12-21 call_raw ctl=23 base 形态实测 115×11; r2.json | 115行×11列(财务指标:日期/数值列) |
| `CWServ.ph_jjf10_jjgszy` | 24 | 2026-12-21 call_raw ctl=24 出数 1×1; r2.json | 1行×1列 id="jjjl0000031"(辅助ID, 供后续页) |
| `CWServ.ph_jjf10_reits` | 23 | 2026-12-21 call_raw ctl=23 出数 2×12; r2.json | 2行×12列(REITs项目公司信息:名称/成立日/注册资本/法人/经营范围) |
| `CWServ.ph_jjf10_v2_cc` | 23 | 2026-12-21 call_raw ctl=23 出数 6×1; r2.json | 6行×1列(报告期日期列表 2026-09-30...) |
| `CWServ.ph_jjf10_xsjj` | 22 | 2026-12-21 call_raw ctl=22 base 出数; H5 tdx-f10-jj@1.87 js/page-jj-index.js 模板 [… | 21行×4列(2结果集: N001/hydm/N002/N003=90.55...; 基金代码入参) |
| `CWServ.ph_tdxdatacenter_cb_tjcb` | 33 | 2026-12-21实测; 参数来自gap/datacenter.md | 6行×4列财报报告期清单(N001代码/N002报告期/N003起/N004止); 子表号003→5×1数值汇总 |
| `CWServ.ph_tdxdatacenter_dsjxy` | 31 | 2026-12-21 call_raw实测, 12177字节正文; 25号笔记曾判-1005(参数错), 本次用tap真实参数解开 | 3表×14列; 大数据选股; timetype=3; 参数模板来自 tdx-dsjxy@1.04.tap js/2.js |
| `CWServ.ph_tdxdatacenter_dzjy_kzzxq` | 36 | 2026-12-21实测; 参数来自ctl-from-cap1030.json | 8行×N列(大宗交易个股详情: N001日期20260827/N002=127.192/N003=138.9/N004=694500...) |
| `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzs` | 40 | 2026-12-21 call_raw实测, 25810字节正文; 参数来自 tap JS + 30号笔记 | 2表; 表1=728行×4列(个股PE/行业PE/日期/行业名); 年段键3Y/5Y/10Y, 第三参1-4=PE/PB/PS/PCF |
| `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt` | 40 | 2026-12-21 call_raw实测出数; 参数来自 tdx-card-gzzc@1.03.tap js/2.js 静态解开 + verified-ex… | 1行×5列: N001=20261221 N002=74.3569(PE) N003=88.60(百分位) N004=高估 N005=文字说明 |
| `CWServ.ph_tdxdatacenter_tdxrb_hk_rqb` | 38 | 2026-12-21 call_raw实测; 参数来自verified-extra-commands.json | 100行×10列(港股热榜: N001日期/N002排名/N003名称/N004代码/N005数值...); 与tdxrb_qh期货榜/usa_rqb美股榜同族 |
| `CWServ.ph_tdxdatacenter_tjcb_cwfx_cwbhqs` | 42 | 2026-12-21实测; 参数来自notes33+gscb tap js | 1行×N列财务变化排名(N001报告期/N002贵州茅台/N003酿酒/N004=4.86/N005=2/36/N006=出色/N007=8...); 需真实早日期, 用当天日期空表 |
| `CWServ.ph_tdxdatacenter_tjcb_sy` | 33 | 2026-12-21 call_raw实测; ctl勘误39→33(pcap 0x21, verified-extra); 参数来自tap JS 26.js … | 20行×8列(财报批次列表: N001代码/N002名称/N003报告期/N004公告期/N005营收/N006净利/N007同比/N008序号) |
| `CWServ.ph_tdxdatacenter_tjcb_zyyw` | 35 | 2026-12-21实测; 参数来自notes33+接口目录 | 3行×4列主营构成(N001茅台酒/N002营收/N003占比86.27/N004=2.18); 用真实代码+历史报告期 |
| `CWServ.ph_tdxdatacenter_zttz_xqy` | 34 | 2026-12-21 call_raw实测; 参数来自verified-extra-commands.json(880703人形机器人) | 1行×9列(主题投资概念简介: N002=880703 N003=2998 N005=人形机器人 N006=概念长文本 N007=关键词数组 N008=图片URL) |
| `CWServ.ph_zt_lhb_sy_yzxq` | 26 | 2026-12-21实测; 参数来自notes48(00402+空名) | 1行×3列(游资详情); 第2参游资名传空, 传具体名反而-1002 |
| `CWServ.tdx_vote` | 17 | 2026-12-21 call_raw实测; gap-inventory observed_not_implemented(20帧) | 出数1行×5列(id/votenum/votenum1/votenum2/flag); 参数来自cap_1023.json抓包原文 |
| `DataAggregation.queryBigDataEffect` | 36 | 2026-12-21 call_raw实测; ctl=36来自verified-extra(原35错); year=2025数字型; 之前ctl35报"For… | ctl勘误35→36; 出14751字节; 首行[[0,"",56,"",""]]=56条事件; R1=56条大数据效应事件JSON(N002类别/N014事件名/N004-N007日期/N015数值/N008说明),… |
| `DataAggregation.queryCardInfoContainPB` | 40 | 2026-12-21 call_raw实测(Legacy聚合格式,裸数组); 参数来自verified-extra-commands.json | 出数13769字节; 表头R1/R2/R3=个股看点/投资者问答/摘要(各一段JSON文本); 800目录外硬遗漏 |
| `DataAggregation.queryKxdz` | 27 | 2026-12-21 call_raw实测; 参数来自31号笔记(catalog实测沉淀) | 出数792字节; 9列(userId/nickname/winRate/winCount/...); pageSize可调行数; 用户收益率排行榜 |
| `DataAggregation.queryRecommendedKeywords` | 42 | 2026-12-21 call_raw实测; ctl=42来自26号笔记(0x2A), 参数[]来自03号笔记 | 出数2906字节; 3列(name/type/keyword)×76行; 推荐搜索热词/功能入口 |
| `HQServ.FXT` | 12 | 2026-12-21 call_raw ctl=12 bare 出数; r3/r4.json | ListHead 10列(Data/Second/Open/High/Low/Close/Amount/VolInStock/Volume/Settle), List 20行; base 形态返回 Setcode:0 … |
| `HQServ.PBDeepWarn` | 19 | 2026-12-21 第七轮 Blutter 核实: pb_deepwarn_req 构造含 9 个命名参数(含 codeRetLast, BuilderIn… | ctl=0x13(19); 出993B protobuf(20条异动预警): f2重复条目每条含1a06股票代码(603282/603341...)+排名+嵌套warnatom(价格/成交量float); 响应=bas… |
| `HQServ.PBGPTips` | 17 | 2026-12-21 call_raw实测+wire解码; args_hex来自ctl_map/raw_args.json | 出80字节protobuf; field2=2,field3=920091,field4=嵌套公告结构(字段2代码,字段7/9/10/11/12/14=YYYYMMDD日期列); 之前失败因传文本字节 |
| `HQServ.PBMoreGPData` | 21 | 2026-12-21 call_raw实测; 参数来自notes07实装回执+tap pb_moregpdata_req | 出18909字节管道分隔表(板块异动): 881006\|起止日期\|4\|涨幅\|600583\|海油工程\|10.42...; 裸protobuf发送; schema来自tap包protocol_mp+notes07 |
| `HQServ.PBPzxh` | 15 | 2026-12-21 call_raw实测; gap-inventory observed_not_implemented(5帧) | 出数1624字节protobuf; 含选股机器人/推荐股票字段; 参数来自cap_1023.json抓包原文 |
| `HQServ.PBQQMonth` | 18 | 2026-12-21实测; 参数来自notes19(期权链打通) | 出54字节protobuf(裸): f2=4(月份数), f3=packed月份[b414/8d15/8f15/9215]=2611/2612/2703/2706; 期权标的下一步月份链; 需proto解码 |
| `HQServ.PBQQTXCode2` | 20 | 2026-12-21实测; 参数来自notes19(期权链打通) | 出670-690字节protobuf T型链(裸,非ResultSets): f2重复结构{行权价float,认购/认沽代码1000130xx,名称50ETF3月认沽2650...}; width字段不影响返回; 期权… |
| `HQServ.PBQQUnderly2` | 21 | 2026-12-21实测; 参数来自notes19(期权链打通, ctl=0x15) | 出226字节protobuf(裸,非ResultSets): 9个标的PBQQ链(510050上证50ETF/510300沪深300ETF/510500中证500ETF/588000科创50ETF...), 期权T型链… |
| `HQServ.PBSYSINFO` | 18 | 2026-12-21 call_raw实测; args_hex来自ctl_map+raw_args.json | 出16字节protobuf(回显type=2,code=920091); 之前失败因传原始文本字节,正确用Base64:前缀; 系统信息响应较简单 |
| `HQServ.PBSample` | 17 | 2026-12-21 call_raw ctl=17: rawhex 与 Base64: 前缀两形态均出包; r1b.json | 987B protobuf: f4=code 002293, f6=pre_close(13.36), f8=packed 240×float32 分时价格; 库 get_intraday_samples 已可调用 |
| `HQServ.PBTickEx` | 17 | 2026-12-21 库调用 + H5 tdx-qjtj@1.18 js 模板 | 实测 10 条逐笔 Ticks; 库 get_ticks 已实装 |
| `HQServ.PBTipinfo` | 18 | 2026-12-21 call_raw实测; gap-inventory observed_not_implemented(90帧) | 出数321字节protobuf; 含title/content(公告提示); 参数来自cap_1023.json抓包原文 |
| `HQServ.SymbolFinder` | 21 | 2026-12-21 call_raw ctl=21 bare 出数; note32 参数模板; r12.json | ListHead 6列(Setcode/Code/Name/Spell/Addr/BelongHY) + List 10行(60050x 等); base 形态 List 空 |
| `HQServ.hq_nlp_abnormal_gold` | 29 | 2026-12-21 call_raw ctl=29 bare 出数; 模板来自 tdx-card-zdgz@1.01 pagejson/page_footb… | 41行×39列(异动个股: N001代码/N002市场/N003名称/N004涨跌...); 2结果集 |
| `HQServ.hq_nlp_app_gxd` | 23 | 2026-12-21 call_raw ctl=23 bare 出数; 模板来自 tdx-qjtj@1.18 js/qjtj-kx-index.js; r9.… | 1行×33列(ans/code/market/begindate/enddate/zdf_market/zdf_hy/beta/shape_type/buy_cdd/...); 注意键名大写 Code/Market/B… |
| `HQServ.hq_nlp_app_peg` | 23 | 2026-12-21 call_raw ctl=23 bare 出数; 模板来自 tdx-card-qsxg@1.02 pagejson/page_qsqd.… | 11行×10列(code/market/name/chosen_date/growthFromChosen/maxRetracement/shiftOut_date/shiftOut_profit/shiftOut_r… |
| `HQServ.hq_nlp_db` | 18 | 2026-12-21 call_raw ctl=18 bare 出数; base 形态返回 {}; r4.json | 2结果集: 第1表 ans/date/time/total/index/num; 第2表 code/name/close/now/zf/bias/jz_diff/sc |
| `phbkf10_cpbd` | 21 | 2026-12-21 call_raw实测; 参数来自notes22/gap-datacenter/48号笔记 | type=00105→5行×6列筹码变动榜(日期/个股/代码/标志/标志/数值); 00104→241行板块成分; 00101→概念简介; 关键是第2参用板块代码881001非个股代码 |

### 附录：通道通但未出数（13 条，`catalog/channel_ok.json`）

> 服务端回 `ErrorCode=0`、给出空骨架 → **不是产品**（不进 `products.json` / `pb_products`）。
> `ctlmap.status(cmd) == "channel_ok"`；`call_cmd` 查得到 ctl，空表时抛 `EmptyResult` 并在消息里说明。

| 命令 | ctl | 实测结果 | 备注 |
|---|---:|---|---|
| `CWServ.ph_zt_lhb_sy_ggxq_kzz` | 30 | ErrorCode=0 骨架7列 Content空 | 龙虎榜-营业部个股详情? |
| `CWServ.ph_zt_lhb_sy_yz` | 24 | ErrorCode=0 骨架9列 Content空 | 龙虎榜-游资 |
| `CWServ.ph_tdxdatacenter_hsgt_v3_ggxq` | 38 | ErrorCode=0: 返回1×1 null 或空骨架 | 沪深港通-个股详情 |
| `CWServ.ph_jjzt_lofjjfl` | 24 | ErrorCode=0 骨架列含 SC 等, Content空 | 基金专题-LOF基金分类 |
| `CWServ.ph_jjzt_jjgspk` | 23 | ErrorCode=0 骨架10列 Content空 | 基金专题-基金公司PK |
| `CWServ.ph_sjscjj_gpxj` | 23 | ErrorCode=0 骨架列 bgq, Content空 | 数据商城-股票询价 |
| `CWServ.phbkf10_zj` | 19 | ErrorCode=0 空 | 板块F10-中介? |
| `CWServ.app_keyboard_gg` | 24 | 通道通: ErrorCode=0, 6列骨架Content空 | 通道通/待参数 |
| `CWServ.ph_jjzt_etf_sx` | 23 | 通道通: 12参数空串返回2张空表 | 通道通/待参数 |
| `CWServ.ph_datacenter_zdt_ggzdfx` | 33 | 通道通: ErrorCode=0 9列骨架空 | 通道通/待参数 |
| `CWServ.ph_zt_lhb_sy_ggxq_bg` | 29 | 通道通: ErrorCode=0 7列空 | 通道通/待参数 |
| `CWServ.ph_tdxdatacenter_dzjy_yybxq` | 36 | 通道通(001)/库错(007) | 通道通/待参数 |
| `CWServ.ph_zx_cjrl_new` | 23 | SHAPE_PASSED: ErrorCode=0, 表1 7列空, 表2 TDate回显2026-12-19 | 通道通/待参数 |

### 附录：定性 DEAD 的 3 条（`catalog/dead_cmds.json`）

| 命令 | 替代指引 |
|---|---|
| `CWServ.ph_tdxdatacenter_tfp` | 旧名，已由 `tfp_v2_*` 家族（ctl 32/35–38，10 条已实现）替代 |
| `CWServ.ph_tdxdatacenter_cgfx` | 旧名，已由 `cgfx_*` 子命令（16 条）替代 |
| `HQServ.hq_nlp_outer_live` | 备用名，主名 `HQServ.hq_nlp_app_hundred_high`（ctl 32）已实现 |

---

