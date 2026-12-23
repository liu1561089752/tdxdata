# v0.4 产品化映射表（45 条 VERIFIED 逐条落地）

> 输入：`research/unlocked/registry.json`（`unlock/unsolved-20261221` 分支，61 条 = 45 VERIFIED / 13 CHANNEL_OK / 3 DEAD）
> 权威来源：`docs/arch-productization-v0.4.md` §3（本文件是它的落盘副本 + 对账 + 偏差记录）
> 生成/核对：`tests/test_unlock_registry.py`（45/13/3 对账）、`tests/test_v0_4_products.py`、`tests/test_v0_4_pb.py`
> 状态：**定稿**（2026-12-23，随 v0.4.0 发布；发布流程见 `docs/RELEASE.md`）

## 1. 判定树（机械规则，新增条目照此归类）

```
一条实测出数(VERIFIED)命令 →
 ① 已有 Client 具名方法（typed/翻页/结构化模型）？ → 主入口=具名方法；**不**再进 products/pb_products；补 registry/测试/文档
 ② 已有同名产品位（products 或 pb_products 已登记该 cmd）？ → 复用；只补 registry/测试
 ③ 回包能被 session.parse 解析（ResultSets dict / TQL 信封 / 裸数组错误体）？ → products.json（get() 可达）
 ④ 否则（protobuf / bare JSON 对象 / ListHead+List / 管道文本 / base64 包裹）→ pb_products（call_pb 可达）
 ⑤ ErrorCode=0 骨架空（CHANNEL_OK）→ 不产品化，进 catalog/channel_ok.json
 ⑥ 服务端无响应/旧名（DEAD）→ dead_cmds.json
```

列含义：`形式` P=`products.json`（`get()`）/ B=`pb_products`（`call_pb()`）/ M=既有具名方法 / R=已有产品（只补溯源）；
`形态` 是合并后 `ctl_map.json` 的 `form`；参数里的 `@code@`/`#date#`/`@jgid@` 是占位符（`_fill` 替换），其余**字面量原样保留**。

## 2. 45 条映射表

| # | 命令（registry 键） | ctl | 形态 | 形式 | 落地键名 | params 模板 | 返回处理 | 域 |
|---:|---|---:|---|---|---|---|---|---|
| 1 | HQServ.PBTipinfo | 18 | base(PB) | M | `get_stock_tips` | — | protobuf → `sections/pb_channels._fetch_pb_table` | 行情 |
| 2 | HQServ.PBPzxh | 15 | base(PB) | M | `get_intraday_signals` | — | 同上 | 行情 |
| 3 | HQServ.PBSYSINFO | 18 | base | **B** | `pb_sysinfo` | `"Base64:CgUKA0dCSxICGgY5MjAwOTE="` | 16B protobuf → `decode_any` 返 pb tree | 行情 |
| 4 | CWServ.tdx_vote | 17 | **bare**（实测） | **P** | `tdx_vote` | `{"action":"vote_get","ids":["@code@"],"uid":"","type":1}` | ResultSets 1×5 → `Table` | 资讯与AI |
| 5 | CWServ.ph_agf10_rdtc_bkztdb | 29 | **call** | **P** | `agf10_rdtc_bkztdb` | `["001","@code@","","",0]` | ResultSets 23×2（主题板块字典） | 板块与行业 |
| 6 | CWServ.ph_tdxdatacenter_tdxrb_hk_rqb | 38 | base | R | `hk_rqb`（已有） | 现值 `["001"]` | 表 100×10 | 龙虎榜与两融 |
| 7 | CWServ.ph_tdxdatacenter_zttz_xqy | 34 | base | R | `zttz_xqy`（已有） | 现值 `{"Params":["00301","880703","2"]}`（信封直通，**不动**） | 表 1×9 | 其他 |
| 8 | CWServ.ph_tdxdatacenter_tjcb_sy | 33 | base | **P** | `tjcb_sy` | `["00101","1"]` | ResultSets 20×8 | 其他 |
| 9 | CWServ.ph_tdxdatacenter_dsjxy | 31 | base | R | `dsjxy`（已有） | 现值 `["00101","3","","",0]`（timetype=3 与实测一致） | 3 表×14 列 | 其他 |
| 10 | DataAggregation.queryKxdz | 27 | bare | R | `queryKxdz`（已有） | 现值 `[{"queryType":"1","cycleTime":"0","currentPage":"1","pageSize":"4"}]` | 表 | 其他 |
| 11 | CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt | 40 | base | **P** | `gzzc_ggxq_gzzt` | `["@code@","1"]` | ResultSets 1×5（N002=PE / N003=百分位 / N004=档位 / N005=说明） | 估值 |
| 12 | DataAggregation.queryCardInfoContainPB | 40 | bare | **P** | `queryCardInfoContainPB` | `[{"cardId":"HEAR_MESSAGE_CARD"}]` | 表 13.7KB（列名 R1/R2/R3，单元格是 **JSON 文本**，需二次 `json.loads`） | 其他 |
| 13 | HQServ.PBGPTips | 17 | base | **B** | `pb_gptips` | `"Base64:CgUKA0dCSxICGgY5MjAwOTE="` | 80B protobuf（field4 嵌套公告结构含 YYYYMMDD 列） | 行情 |
| 14 | HQServ.PBMoreGPData | 21 | base（实为裸 proto） | **B** | `pb_moregpdata` | `"Base64:CgUKA0dCSxABGgY4ODEwMDYgBw=="` | 18.9KB **管道分隔文本**（`decode_any` → `("raw", bytes)`，按 `|`/换行切） | 行情 |
| 15 | phbkf10_cpbd（= `CWServ.phbkf10_cpbd`） | 21 | base | **P**（新表） | `bkf10_cpbd` | `["00105","881001","1"]` | ResultSets 5×6（筹码变动榜） | F10与个股资料 |
| 16 | CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzs | 40 | base | **P** | `gzzc_ggxq_gzzs` | `["@code@","3Y","1"]` | 2 表；`parse` 只回**主表** 728×4（p3=1..4 → PE/PB/PS/PCF） | 估值 |
| 17 | DataAggregation.queryBigDataEffect | 36 | bare | **P** | `queryBigDataEffect` | `[{"year":2025,"timetype":"3"}]` | TQL 信封 → `parse` PASS；**`year` 必须是 int** | 其他 |
| 18 | CWServ.ph_tdxdatacenter_cb_tjcb | 33 | base | **P** | `cb_tjcb` | `["001","@code@",""]` | 6×4（报告期清单）；子表号 003 → 5×1 | 财报 |
| 19 | CWServ.ph_tdxdatacenter_dzjy_kzzxq | 36 | base（实测；旧标 call 仅 tap JS 单源） | **P** | `dzjy_kzzxq` | `["002","@code@","0",0,0]` | 8×N | 新股与再融资 |
| 20 | CWServ.ph_agf10_gzfx | 22 | base | **P** | `agf10_gzfx` | `["@code@","1Y","PE"]` | 242×2（N002 日期 / N008 PE 值）；p2∈{1Y,3Y}×p3∈{PE,PB} | F10与个股资料 |
| 21 | CWServ.ph_zt_lhb_sy_yzxq | 26 | base | **P** | `zt_lhb_sy_yzxq` | `["00402","","","",""]` | 1×3；**第 2 参必须空串**（传具体名 -1002） | 龙虎榜与两融 |
| 22 | CWServ.ph_tdxdatacenter_tjcb_cwfx_cwbhqs | 42 | base | **P** | `tjcb_cwfx_cwbhqs` | `["00101","@code@","#date#"]` | 1×N；**必须显式 `date=`**（用当天日期 → 空表） | 其他 |
| 23 | CWServ.ph_tdxdatacenter_tjcb_zyyw | 35 | base | **P** | `tjcb_zyyw` | `["00101","@code@","#date#"]` | 3×4 | 其他 |
| 24 | HQServ.PBQQUnderly2 | 21 | base(PB) | M | `option_underlyings` | — | `hq_extra.parse_qq_underly` | 行情 |
| 25 | CWServ.ph_agf10_slsqy | 23 | base | **P** | `agf10_slsqy` | `["@code@"]` | 1×6（F10 风险提示） | F10与个股资料 |
| 26 | HQServ.PBQQMonth | 18 | base(PB) | M | `option_months` | — | `hq_extra.parse_qq_month` | 行情 |
| 27 | HQServ.PBQQTXCode2 | 20 | base(PB) | M | `get_option_chain` | — | `hq_extra.parse_qq_chain` | 行情 |
| 28 | HQServ.PBDeepWarn | 19 | base(PB) | **B** | `pb_deepwarn` | `"Base64:CgIoABAAGP///////////wEgASgBMgBIAA=="` | 响应是 **base64(protobuf)** 993B（20 条预警，f2 嵌套 warnatom）→ 先 `base64.b64decode` 再 `hd.decode_any` | 行情 |
| 29 | HQServ.PBSample | 17 | **pb_raw** | M | `get_intraday_samples` | — | `hq_pb` 分时 240 点 | 行情 |
| 30 | HQServ.PBTickEx | 17 | base(PB) | M | `get_ticks` | — | `hq_extra.ticks` | 行情 |
| 31 | CWServ.ph_jjf10_cwxqy | 23 | base | **P** | `jjf10_cwxqy` | `["zyzb","510050"]` | 115×11（**基金码字面量，绝不能写 `@code@`**） | 基金与ETF |
| 32 | CWServ.ph_jjf10_ccxqy | **23**（★26→23） | base | **P** | `jjf10_ccxqy` | `["zcpzb","510050","",0,0]` | 10×6 | 基金与ETF |
| 33 | CWServ.ph_jjf10_bxxqy | 23 | base | **P** | `jjf10_bxxqy` | `["lsjzb","510050",1]` | 20×5 | 基金与ETF |
| 34 | CWServ.ph_jjf10_reits | 23 | base | **P** | `jjf10_reits` | `["xmgs","508000"]` | 2×12（子模式 `xmgs`/`xmgk` 在文档标注，不拆两产品） | 基金与ETF |
| 35 | CWServ.ph_jjf10_v2_cc | 23 | base | **P** | `jjf10_v2_cc` | `["007","510050","",0,0]` | 6×1 | 基金与ETF |
| 36 | CWServ.ph_jjf10_jjgszy | 24 | base | **P** | `jjf10_jjgszy` | `["001","510050",0]` | 1×1（值是**辅助 id** `jjjl0000031`） | 基金与ETF |
| 37 | CWServ.ph_agf10_cw_zyzbxqy | 28 | base | **P** | `agf10_cw_zyzbxqy` | `["@jgid@","",""]` + `source` | 5×1（Tdate）；`@jgid@` 缺省 `""` → 本地 `ParamError` | 财报 |
| 38 | HQServ.hq_nlp_db | 18 | **bare** | **B** | `pb_hq_nlp_db` | `[{"ReqId":"2000","Code":"510050",...}]` | 2 结果集 JSON → dict；**base 形态回 `{}`** | 行情 |
| 39 | HQServ.FXT | 12 | **bare** | **B** | `pb_fxt` | `{"Code":"600519","Setcode":1,"Period":0,"WantNum":20}` | `ListHead`+`List` JSON → dict（10 列/20 行） | 行情 |
| 40 | HQServ.hq_nlp_abnormal_gold | 29 | **bare** | **B** | `pb_hq_nlp_abnormal_gold` | `[{"ReqId":"2044","sortTpye":"38",...}]` | 2 结果集（41×39）；**键名 `sortTpye` 是服务端拼写，不许改** | 行情 |
| 41 | HQServ.hq_nlp_app_peg | 23 | **bare** | **B** | `pb_app_peg` | `[{"ReqId":"200316","safeScore":"60",...}]` | 11×10 | 行情 |
| 42 | HQServ.hq_nlp_app_gxd | 23 | **bare** | **B** | `pb_app_gxd` | `[{"ReqId":"2000","BeginDate":"2026-05-01",...}]` | 1×33；键名大写 | 行情 |
| 43 | CWServ.ph_jjf10_xsjj | 22 | base | **P** | `jjf10_xsjj` | `["510050"]` | 2 结果集 21×4 | 基金与ETF |
| 44 | HQServ.SymbolFinder | 21 | **bare** | **B** | `pb_symbolfinder` | `{"CodePrefix":"6005","Offset":0,"MaxCount":10,...}` | `ListHead` 6 列 + `List` 10 行；base 形态 List 空 | 行情 |
| 45 | DataAggregation.queryRecommendedKeywords | **42**（main 41→42） | bare | R | `queryRecommendedKeywords`（已有） | 现值 `[]` | 表 76×3 | 其他 |
| **合计** | **45 条**（P=23 / B=10 / M=7 / R=5） | | | | | | | |

## 3. 对账（实测，与 `products.json` 一致）

| 项 | 结果 |
|---|---|
| `products` | **525** = 502 + 23（P 行） |
| `pb_products` | **50** = 40 + 10（B 行） |
| 具名方法 | 7 条（既有，**本批新增 0 个方法**） |
| 已有产品只补溯源 | 5 条（R 行，`ctl` / `domain` 无需改动，`queryRecommendedKeywords` 的 ctl 41→42 已在 v0.4 T03 修正） |
| 域分布（23 条新增） | 基金与ETF +7、F10与个股资料 +3、财报 +2、估值 +2、其他 +5、资讯与AI +1、板块与行业 +1、龙虎榜与两融 +1、新股与再融资 +1 = 23 |
| `pb_products` 域 | 10 条全落「行情」（`HQServ.*` 命中 `("HQServ","行情")`） |

> `_meta.域统计` 是 `products.json` 里由 `domains.domain_of()` 现算的字典（`domains.DOMAINS` 顺序，合计 525）。

## 4. 双入口说明（§10-2：`phbkf10_cpbd`）

同一个命令 `CWServ.phbkf10_cpbd`（ctl 21）有两个模式，两个入口都保留：

| 入口 | 参数 | 用途 |
|---|---|---|
| `get("bkf10_cpbd")`（`products.json`） | `["00105","881001","1"]` | 筹码变动榜（表格，5×6） |
| `call_pb("phbkf10_cpbd")`（`pb_products`，带 `note`） | `["00104","881001",1]` | 板块成分原始通道（只服务 00104） |

## 5. 偏差与实现决定（工程侧记录）

1. **`CWServ.tdx_vote` 的域**：架构 §3 表第 4 行写「其他」，但同节「新增 `domains.py` 规则 3 条」
   （含 `("tdx_vote","资讯与AI")`）与对账段（资讯与AI +1、其他 +5）都指向「资讯与AI」。
   本批按**规则 + 对账**执行（`domains.domain_of` 是域的唯一真相源，`tests/test_core.py` 逐条比对），
   故 `tdx_vote.domain == "资讯与AI"`。
2. **3 条新规则会移动 7 条既有条目的域**（如实改 `domain` 字段，否则与 `domain_of` 不一致）：
   `phbkf10_lhgjtf` → F10与个股资料；`jjf10_jjgk_xqy` / `jjf10_v2_sdcyr` / `jjf10_gmfexqy` /
   `jjf10_jjbx` / `jjf10_jjzl` → 基金与ETF；`pb_products.phbkf10_cpbd` → F10与个股资料。
3. **`_meta` 里新增 `域统计` 键**（字典）：原 `_meta["域分类"]` 是一句 provenance 字符串（不是统计），
   为了让"域统计可机读/可比对"，新增 `域统计` 而不改 `域分类` 的类型。
4. **`queryBigDataEffect` 的 `year` 是 int**：`_fill` 只做占位符替换、不做类型转换，故不给它造 `#year#` 占位符。
5. **`@jgid@` 不在 `get()` 里隐式联网**（§10-4）：`products.agf10_cw_zyzbxqy.source` 记了取值方式，
   缺参时本地 `ParamError`（`tests/test_param_slots.py` / `tests/test_v0_4_products.py` 守）。
6. **`HQServ.PBSample` 是 `form=pb_raw`**：`build_body` / `session.body_of` 遇它抛 `ProtocolError`
   并指路 `call_pb()` / `get_intraday_samples()`（v0.4 T11）；它只走具名方法，不进 `products`/`pb_products`。
7. **`tjcb_sy` 与 dead 快照冲突（架构未预见，T07b 已按主理人决定收口）**：`CWServ.ph_tdxdatacenter_tjcb_sy` 是 unlock 2026-12-21 实测 VERIFIED 的产品（§3 表第 8 行，20×8），但 main/unlock 的 `dead_cmds.json`（2026-10-31 负证据快照）里仍有它，且 `ctl_map` 无 `verified` 布尔。T07b 以新实测为准：**从 `dead_cmds.json` 移除**（dead **40→39**）并补入 `verified.json`（`rows=20, cols=8, params=["00101","1"], checked_at=2026-12-22`；verified_rows **421→422**），`ctlmap.status(cmd) == "verified"`、`tier_for(cmd) == "verified"`；`get("tjcb_sy")` 与 `call_cmd(cmd)` 均放行（T13 的 `get()` dead 旁路已随之删除）。

## 6. 发布定稿对账（2026-12-23）

| 项 | 定稿值 | 守卫 |
|---|---|---|
| 版本 | 0.4.0（无破坏性变更） | `tests/test_version.py`、`tests/test_packaging.py` |
| unlock 口径 | 61 = 45 VERIFIED / 13 CHANNEL_OK / 3 DEAD | `tests/test_unlock_registry.py` |
| `products` / `pb_products` | 525 / 50（合计 575） | `tests/test_v0_4_products.py`、`tests/test_v0_4_pb.py`、`tests/test_core.py` |
| `ctl_map` | 802 条（`verified` 546 / `verified_rows` 422 / `dead` 39 / `channel_ok` 13） | `tools/gate.py` 第 3–5 条 |
| 错误语义 | channel_ok 空结果 / DEAD 旧名带替代 / `@jgid@` 缺参 `ParamError` | `tests/test_channel_ok.py`、`tests/test_dead_cmds.py`、`tests/test_param_slots.py` |
| 性能 | 7 项指标 6 项达标，`import_ms` 按文档允许 no-op（证据见 `docs/PERF.md`） | `tests/test_bench_smoke.py` |
| 发布产物 | wheel 0.4.0（纯标准库、`py.typed`、9 个 catalog json） | `tools/verify_release.py` |

口径说明：`dead` 为 **39**（不是 40）——T07b 把 unlock 实测出数的 `tjcb_sy` 移出了 `dead_cmds.json`；
`verified_rows` 为 422（`tjcb_sy` 20×8 计入）。`ctl_map` 与 `products` 的域/ctl 对账由 `tools/gate.py` 与
`tests/test_ctlmap.py` 逐条校验。
