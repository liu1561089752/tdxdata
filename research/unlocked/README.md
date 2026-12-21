# 未解接口解开成果（unlock/unsolved-20261221 分支）

> 更新：2026-12-21 20:40　方法：静态分析（.tap 包解 H5 JS 参数 + catalog/notes 提取 ctl + DEX proto schema）+ 联网实测（`datacenter.call_raw`）

> **登记纪律**：每解开一条立即写入 `registry.json` 并 git commit，防止解开后未登记导致成果丢失。

## 状态统计（最终）

| 状态 | 条数 |
|---|---:|
| VERIFIED（实测出数） | **18** |
| DEAD | 0 |
| **合计目标** | **18** |

> 18 条目标全部解开并实测出数。其中 2 条为 800 目录外硬遗漏（`gzzt`、`queryCardInfoContainPB`），已正式登记进 `ctl_map.json`。

## 一、本轮新解开（9 条，2026-12-21 20:20–20:40）

| 命令 | ctl | 参数 | 结果 | 关键突破点 |
|---|---:|---|---|---|
| `CWServ.ph_tdxdatacenter_tjcb_sy` | 33 | `{"Params":["00101","1"]}` | 20行×8列财报批次列表 | **ctl 勘误 39→33**（pcap 0x21）；参数来自 gscb tap JS 26.js |
| `CWServ.ph_tdxdatacenter_zttz_xqy` | 34 | `{"Params":["00301","880703","2"]}` | 1行×9列概念简介（人形机器人） | 参数来自 verified-extra；880703=概念板块码 |
| `CWServ.ph_tdxdatacenter_tdxrb_hk_rqb` | 38 | `{"Params":["001"]}` | 100行×10列港股热榜 | 参数来自 verified-extra |
| `DataAggregation.queryBigDataEffect` | 36 | 裸`[{"year":2025,"timetype":"3"}]` | 14751字节/56条事件（2026年51条） | **ctl 勘误 35→36**；year 必须数字型非字符串；ctl=35 报"数据中心执行失败" |
| `CWServ.phbkf10_cpbd` | 21 | `{"Params":["00105","881001","1"]}` | 5行×6列筹码变动榜（00104→241行成分） | 第2参用**板块代码 881001** 非个股代码；notes22/gap 笔记 |
| `HQServ.PBMoreGPData` | 21 | 裸protobuf `0a050a0347424b10011a063838313030362007` | 18909字节管道分隔表（板块异动） | Head=GBK/SetCode=1/Code=881006/Type=7；notes07 实装回执 + tap proto schema |
| `HQServ.PBSYSINFO` | 18 | `Base64:CgUKA0dCSxICGgY5MjAwOTE=` | 16字节protobuf（回显type/code） | 之前失败因传**原始文本字节**，正确用 `Base64:` 前缀 |
| `HQServ.PBGPTips` | 17 | `Base64:CgUKA0dCSxICGgY5MjAwOTE=` | 80字节protobuf（嵌套公告日期结构） | 同上；field7/9/10/11/12/14=YYYYMMDD 日期列 |
| `CWServ.ph_agf10_rdtc_bkztdb` | 29 | `{"CallName":"ph_agf10_rdtc_bkztdb","Params":["001","603028","","",0]}` | 23行×2列主题板块字典 | **DEAD 翻案**：必须用 **call 形态**（带 CallName），之前 base 形态缺 CallName 误判死 |

## 二、上轮已解开（9 条）

| 命令 | ctl | 参数 | 结果 |
|---|---:|---|---|
| `HQServ:PBTipinfo` | 18 | `Base64:CgIoABABGgY5OTk5OTggAg==` | 321字节protobuf（公告提示，含title/content） |
| `HQServ:PBPzxh` | 15 | `Base64:CgIoABAB` | 1624字节protobuf（选股机器人/推荐股票） |
| `CWServ.tdx_vote` | 17 | `{"action":"vote_get","ids":["600148"],"uid":"","type":1}` | 1行×5列投票 |
| `CWServ.ph_tdxdatacenter_dsjxy` | 31 | `{"Params":["00101","3","","",0]}` | 3表×14列大数据选股 |
| `DataAggregation.queryKxdz` | 27 | `{"queryType":"1","cycleTime":"0","currentPage":"1","pageSize":"4"}` | 9列×N行收益率排行榜 |
| `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt` 🆕目录外 | 40 | `{"Params":["603439","1"]}` | 1行×5列国资主题估值 |
| `DataAggregation.queryCardInfoContainPB` 🆕目录外 | 40 | `[{"cardId":"HEAR_MESSAGE_CARD"}]` | 13769字节个股卡片聚合 |
| `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzs` | 40 | `{"Params":["603439","3Y","1"]}` | 2表/728行个股vs行业估值时序 |
| `DataAggregation.queryRecommendedKeywords` | 42 | `[]` | 76行推荐搜索热词 |

## 三、ctl 勘误（本次）

| 命令 | 原 ctl | 实测正确 ctl |
|---|---:|---:|
| `CWServ.ph_tdxdatacenter_tjcb_sy` | 39 | **33** |
| `DataAggregation.queryBigDataEffect` | 35 | **36** |
| `DataAggregation.queryRecommendedKeywords` | 41 | **42** |

## 四、正式登记到 ctl_map.json

- 新增 `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt`（ctl=40）— 800 目录外硬遗漏
- 新增 `DataAggregation.queryCardInfoContainPB`（ctl=40, bare）— 800 目录外硬遗漏
- 勘误 3 条 ctl（见上表）；`agf10_rdtc_bkztdb` form 改 `call` + 写 `form_measured.json`
- `queryBigDataEffect` / `phbkf10_cpbd` / `zttz_xqy` / `tjcb_sy` 补真实参数模板

## 五、解开方法沉淀（可复用）

1. **静态拿参数**：H5 `.tap` 包（zip）grep `fwCallTql("命令",{Params:[...]})`；DEX protobuf descriptor（`protocol_mp`）拿 PB 字段号；notes/gap 笔记有大量已实测参数；
2. **静态拿 ctl**：`ctl_map.json` + `pending-params-1023.json` / `ctl-from-all-pcaps.json`；**注意目录 ctl 可能错**，以 pcap/实测为准；
3. **三种 body 形态**：`base`=`{"Params":[...]}`；`bare`=裸数组/对象；`call`=`{"CallName":短名,"Params":[...]}`；PB 命令=`Base64:<b64>` 或裸 protobuf 字节；
4. **PB 命令坑**：传原始文本字节（`\n\x05\n\x03GBK...`）只回 AttachLog/空；必须转 `Base64:` 前缀或裸 protobuf；
5. **编码**：CWServ 返回 GBK（终端乱码但数据完整）；DataAggregation 返回 JSON/Legacy 数组；PB 返回 `{"Length":"N"}+base64(protobuf)` 多层信封；
6. **判死要谨慎**：ConnectionFailed/-1002 常是 **ctl 错或形态错**（如 agf10_rdtc_bkztdb 用 base 判死，换成 call 立刻出数）；翻案优先于判死。

## 六、结论

18 条原「未解开」接口已全部静态定位 + 联网实测出数，无遗留 DEAD。成果已逐条登记 `registry.json` 并 commit 到 `unlock/unsolved-20261221` 分支，主分支未改。
