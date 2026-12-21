# 未解接口解开成果（unlock/unsolved-20261221 分支）

> 更新：2026-12-21 20:17　方法：静态分析（.tap 包解 H5 JS 参数 + catalog 提取 ctl）+ 联网实测（`datacenter.call_raw`）

> **登记纪律**：每解开一条立即写入 `registry.json` 并 git commit，防止解开后未登记导致成果丢失。

## 状态统计

| 状态 | 条数 |
|---|---:|
| VERIFIED | 9 |
| CTL_FOUND | 2 |
| ARGS_FOUND | 4 |
| CTL_FOUND | 2 |
| DEAD | 1 |
| PENDING | 2 |
| **合计目标** | **18** |

## 一、已解开并实测出数（VERIFIED）

| 命令 | ctl | 参数 | 结果 | 证据 |
|---|---:|---|---|---|
| `HQServ:PBTipinfo`  | 18 | `Base64:CgIoABABGgY5OTk5OTggAg==` | 出数321字节protobuf; 含title/content(公告提示); 参数来自cap_1023.json抓包原文 | 2026-12-21 call_raw实测; gap-inventory observed_not_implemented(90帧) |
| `HQServ:PBPzxh`  | 15 | `Base64:CgIoABAB` | 出数1624字节protobuf; 含选股机器人/推荐股票字段; 参数来自cap_1023.json抓包原文 | 2026-12-21 call_raw实测; gap-inventory observed_not_implemented(5帧) |
| `CWServ.tdx_vote`  | 17 | `{"action":"vote_get","ids":["600148"],"uid":"","type":1}` | 出数1行×5列(id/votenum/votenum1/votenum2/flag); 参数来自cap_1023.json抓包原文 | 2026-12-21 call_raw实测; gap-inventory observed_not_implemented(20帧) |
| `CWServ.ph_tdxdatacenter_dsjxy`  | 31 | `{"Params":["00101","3","","",0]}` | 3表×14列; 大数据选股; timetype=3; 参数模板来自 tdx-dsjxy@1.04.tap js/2.js | 2026-12-21 call_raw实测, 12177字节正文; 25号笔记曾判-1005(参数错), 本次用tap真实参数解开 |
| `DataAggregation.queryKxdz`  | 27 | `{"queryType":"1","cycleTime":"0","currentPage":"1","pageSize":"4"}` | 出数792字节; 9列(userId/nickname/winRate/winCount/...); pageSize可调行数; 用户收益率排行榜 | 2026-12-21 call_raw实测; 参数来自31号笔记(catalog实测沉淀) |
| `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt` 🆕800目录外 | 40 | `{"Params":["603439","1"]}` | 1行×5列: N001=20261221 N002=74.3569(PE) N003=88.60(百分位) N004=高估 N005=文字说明 | 2026-12-21 call_raw实测出数; 参数来自 tdx-card-gzzc@1.03.tap js/2.js 静态解开 + verified-extra-commands.json |
| `DataAggregation.queryCardInfoContainPB` 🆕800目录外 | 40 | `[{"cardId":"HEAR_MESSAGE_CARD"}]` | 出数13769字节; 表头R1/R2/R3=个股看点/投资者问答/摘要(各一段JSON文本); 800目录外硬遗漏 | 2026-12-21 call_raw实测(Legacy聚合格式,裸数组); 参数来自verified-extra-commands.json |
| `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzs`  | 40 | `{"Params":["603439","3Y","1"]}` | 2表; 表1=728行×4列(个股PE/行业PE/日期/行业名); 年段键3Y/5Y/10Y, 第三参1-4=PE/PB/PS/PCF | 2026-12-21 call_raw实测, 25810字节正文; 参数来自 tap JS + 30号笔记 |
| `DataAggregation.queryRecommendedKeywords`  | 42 | `[]` | 出数2906字节; 3列(name/type/keyword)×76行; 推荐搜索热词/功能入口 | 2026-12-21 call_raw实测; ctl=42来自26号笔记(0x2A), 参数[]来自03号笔记 |

## 二、部分解开/待调（CTL_FOUND / ARGS_FOUND）

| 命令 | ctl | 现状 | 证据 |
|---|---:|---|---|
| `HQServ.PBSYSINFO` | 18 | 系统信息 | None |
| `CWServ.ph_tdxdatacenter_tdxrb_hk_rqb` | 38 | 港股人气榜(疑参数待调) | None |
| `CWServ.ph_tdxdatacenter_zttz_xqy` | 34 | 主题投资概念简介 | None |
| `CWServ.ph_tdxdatacenter_tjcb_sy` | 39 | 统计表索引(参数待解) | None |
| `HQServ.PBGPTips` | 17 | PB公告提示 | None |
| `DataAggregation.queryBigDataEffect` | 35 | 命令可达(有响应); 报数据库执行失败(For input string), 疑year需数字型或另一位; 待调 | 2026-12-21 call_raw实测有响应; 参数来自tdx-dsjxy tap js |

## 三、实测失败/服务端无（DEAD）

| 命令 | ctl | 现象 |
|---|---:|---|
| `CWServ.ph_agf10_rdtc_bkztdb` | 29 | 实测连接被服务端中止(ConnectionFailed, 换机重试2轮); 笔记25曾记-1002; 疑ctl错或参数形态不对(call信封?) |

## 四、正式登记到 ctl_map.json（commit 736ccaf）

- 新增 `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt`（ctl=40）—— 国资主题估值，**原 800 目录外硬遗漏**

- 新增 `DataAggregation.queryCardInfoContainPB`（ctl=40, bare）—— 个股卡片聚合，**原 800 目录外硬遗漏**

- 勘误 `DataAggregation.queryRecommendedKeywords`：ctl 41→42（笔记26号 0x2A + 本次实测）

- ctl_map 命令总数：800 → **802**


## 五、解开方法沉淀（可复用）

1. **静态拿参数**：从 `http://data.tdx.com.cn/www/tdx-android-publish/testappinfo/<包名>@<版本>.tap` 下载 H5 包（zip），grep JS 里的 `fwCallTql("命令",{Params:[...]})` 原文；

2. **静态拿 ctl**：`tdxdata/_engine/catalog/ctl_map.json` + notes 的 `pending-params-1023.json` / `ctl-from-all-pcaps.json`；

3. **联网实测**：`datacenter.call_raw(cmd, ctl, body)`；`base` 形态 body=`{"Params":[...]}`，`bare` 形态 body=`[...]`，PB 形态用 `Base64:` 前缀；

4. **编码**：CWServ 返回是 GBK（终端显示乱码但数据完整），DataAggregation 返回是 JSON 表格或 Legacy 数组。


## 六、后续待办

1. `queryBigDataEffect`：命令可达但服务端报「数据库执行失败」，疑数据/权限问题，非参数；

2. `PBGPTips`/`PBSYSINFO`：需正确的 protobuf 二进制参数（本次传文本只回 AttachLog）；

3. `agf10_rdtc_bkztdb`/`tjcb_sy`：稳定 ConnectionFailed，疑 ctl 错或已废弃，需抓包复核；

4. 从 tap 包另发现 `tjcb_*` 家族多条命令（cwfx/gdqk/gsds/gzdb/yfsl/yjgl/xqydb/scbx）——多数已在 800 目录且 verified，可择优补参数模板。
