# PB 请求参数还原清单（Blutter 恢复的 32 个 fetchPB 方法）

> 来源：`Blutter输出_关键dart/request_pb.dart`（Dart AOT 反汇编文本，Blutter 3.6.1）+ `protocol_*.pb.dart` BuilderInfo + `tdx_pb_utilities.dart`。  
> 生成：2026-12-21 第七轮（核实外部 AI 反馈）。不是推断：每行均来自方法体内的 `pb_*_req::pb_*_req` 命名参数表、`PBPublicReqHead::PBPublicReqHead` 参数表、`r1 = "<命令>"` 及 `getAndParsePb` 调用。  
> 机读版：`pb_request_builders.json`；方法入口地址为 `libapp.so` 中 Blutter 标注的地址。

## 一、32 个 fetchPB 方法总表

| fetchPB 方法 | 入口 | PB req 消息（构造字段） | 公共头 | 发送名（ctl） | strFuncData 读取键 | getAndParsePb 额外选项 |
|---|---|---|---|---|---|---|
| `fetchPBOrder` | 0xc96f34 | `pb_order_req`{bReverse,code,head,setcode,startxh,wantNum} | Target+Lang | `HQServ.PBOrder`（15） | Target, Code, Setcode, WantNum, bReverse, Startxh | target |
| `fetchPBTMGTK` | 0xcb1428 | `pb_tmgtk_req`{code,fPrice,head,isbuy,num,setcode} | 6字段完整体 | `HQServ.PBTMGTK`（15） | Setcode, Code, num, fPrice, isbuy | target |
| `fetchPBTMGPX` | 0xcb31cc | `pb_tmgpx_req`{allpk,code,head,num,setcode} | 6字段完整体 | `HQServ.PBTMGPX`（15） | Setcode, Code, num, allpk | target |
| `fetchPBFJB` | 0xcb4688 | `pb_fjb_req`{code,head,setcode} | 6字段完整体 | `HQServ.PBFJB`（14） | Setcode, Code | target |
| `fetchPBONEZJLX` | 0xcb5258 | `pb_onezjlx_req`{code,head,onlytoday,setcode,wantNum} | Target+Lang | `HQServ.PBONEZJLX`（18） | Setcode, Code, Onlytoday, WantNum | target |
| `fetchPBXgsg` | 0xcb5ef8 | `pb_xgsg_req`{head,type} | Target+Lang | `HQServ.PBXgsg`（15） | Target, Type | target |
| `fetchPBZST` | 0xcb65ec | `pb_zst_req`{autoSession,code,date,hasAttachInfo,hasGzhgTime,head,setcode} | Target+Lang | `HQServ.PBZST`（14） | Setcode, Code, Target, Date, Hasgzhgtime, HasAttachInfo, AutoSession | target |
| `fetchPBSymbolFinder` | 0xcb75a0 | `pb_symbolfinder_req`{aPFlag,codePrefix,fMode,filterSC,haveAB,haveAllOther,haveHK,haveQH,haveUS,head,maxCount,mode,noCWJJ,noGN,offset,onlyBKZS,onlyJJ,onlyOther,onlyQQ,onlyStock,onlyTB,onlyZHT,showBZ} | Target+Lang | `HQServ.PBSymbolFinder`（23） | CodePrefix, MaxCount, HaveAB, HaveHK, HaveQH, HaveUS, HaveAllOther, ShowBZ, OnlyStock, noGN, OnlyZHT, onlyZHT, onlyBKZS, onlyJJ, onlyTB, onlyOther, onlyQQ, NoCWJJ, Offset, FLAG, FMode, Mode, Target | target |
| `fetchPBQueue` | 0xcb904c | `pb_queue_req`{code,head,setcode} | Target+Lang | `HQServ.PBQueue`（—） | Setcode, Code | target |
| `fetchPBGbbq` | 0xcb9a9c | `pb_gbbq_req`{code,head,onlyQx,setCode} | Target+Lang | `HQServ.PBGbbq`（15） | SetCode, Code, OnlyQx | target |
| `fetchPBZBCJ` | 0xcba91c | `pb_tick2_req`{bReverse,code,head,setcode,startxh,wantMisc,wantNum} | Target+Lang | `HQServ.PBZBCJ`（15） | Target, Code, Setcode, WantNum, bReverse, Startxh, WantMisc | target |
| `fetchPBPhfbb` | 0xcbb990 | `pb_phfbb_req`{code,head,setcode,wantNum} | Target+Lang | `HQServ.PBPhfbb`（15） | Target, Code, Setcode, WantNum | target |
| `fetchPBEXTick` | 0xcbc5b8 | `pb_tick_req`{autoSession,code,date,hasAttachInfo,hasGzhgTime,head,setcode,startxh,wantNum} | Target+Lang | `HQServ.PBEXTick`（17） | Target, Code, Setcode, Date, WantNum, Startxh, HasAttachInfo, HasGzhgTime, AutoSession, XSFlag | target |
| `fetchPBTickEx` | 0xcbda50 | `pb_tick1_req`{bReverse,code,date,hasAttachInfo,head,setcode,startxh,wantNum} | Target+Lang | `HQServ.PBTickEx`（17） | Target, Code, Setcode, Date, bReverse, WantNum, Startxh, HasAttachInfo | target |
| `fetchPBMySearch2` | 0xcbe5c0 | `pbmp_mysearch2_req`{code,coltype,head,searchItems,sorttype,startxh,underlyNow,wantNum} | Target+Lang；并读 strFuncData["Head"] | `HQServ.PBMySearch2`（20） | Target, Code, Market, UnderlyNow, Coltype, ColType, Sorttype, Startxh, WantNum, SearchItems, Type, ValueType, Relation, Value1, Value2, IntValue, Str, IntArray | target |
| `fetchPBMiscStr` | 0xcc16e4 | `pb_miscstr_req`{blockid,buf,code,head,setCode} | Target+Lang | `HQServ.PBMiscStr`（18） | Target, blockid, setCode, code, buf | target |
| `fetchPBPzxh` | 0xcc2208 | `pb_pzxh_req`{head,type} | Target+Lang | `HQServ.PBPzxh`（15） | Target, Type | target |
| `fetchPBSYSINFO` | 0xcc2cbc | `pb_sysinfo_req`{code,head,setCode,showType} | Target+Lang；并读 strFuncData["Head"] | `HQServ.PBSYSINFO`（18） | Target, setCode, code, showType | target |
| `fetchPBQQUnderly2` | 0xcc3770 | `pbmp_qqunderly2_req`{hasQhqq,head} | ExHQFlag+Target+Lang | `HQServ.PBQQUnderly2`（21） | — | target |
| `fetchPBXmlBlock` | 0xcc4270 | `pb_xmlblock_req`{blockid,blockstyle,blocktype,code,head,setcode} | 6字段完整体；并读 strFuncData["Head"] | `HQServ.PBXmlBlock`（19） | Target, blockid, Blockid, exHQFlag, blocktype, Blocktype, blockstyle, Blockstyle, setcode, Setcode, code, Code | target |
| `fetchPBZstMMLD` | 0xcc64c4 | `pb_zstmmld_req`{code,head,setCode,type} | Target+Lang | `HQServ.PBZstMMLD`（18） | Type, SetCode | target |
| `fetchPBFXT` | 0xcc771c | `pb_fxt_req`{code,hasLtgb,head,period,setcode,wantNum} | Target+Lang | `HQServ.PBFXT`（14） | Target, Code, Setcode, WantNum, Period | target |
| `fetchPBTipinfo` | 0xcc86d8 | `pb_tipinfo_req`{code,head,setcode,type} | Target+Lang | `HQServ.PBTipinfo`（18） | Setcode, Code, Type | target |
| `fetchPBHQInfo` | 0xcc9300 | `pb_hqinfo_req`{bspNum,code,hasCalcInfo,hasCwInfo,hasExtInfo,hasHQInfo,hasProInfo,hasStatInfo,head,setcode,useOName} | Target+Lang | `HQServ.PBHQInfo`（17） | Setcode, Code, HasHQInfo, HasExtInfo, HasStatInfo, HasCwInfo, HasProInfo, HasCalcInfo, BspNum, UseOName | target |
| `fetchPBSdstat` | 0xcc9b30 | `pb_sdstat_req`{head,type} | Target+Lang | `HQServ.PBSdstat`（17） | Type | target |
| `fetchPBDeepWarn` | 0xcca738 | `pb_deepwarn_req`{code,codeRetLast,filterCode,getname,hSetcode,head,itemNum,itemPos,setcode} | Target+Lang | `HQServ.PBDeepWarn`（19） | Setcode, ItemPos, ItemNum, getname, FilterCode, HSetcode, Code, CodeRetLast | target |
| `fetchPBMultiHQ` | 0xccc3b0 | `pb_multihq_req`{closeType,colType,filter,hasbjs,head,noggt,setDomain,sortType,startxh,subCode,trackzs,wantCol,wantNum} | Target+Lang；并读 strFuncData["Head"] | `HQServ.PBMultiHQ`（18） | colIds, WantCol, Target, Lang, SubCode, SetDomain, ColType, Startxh, WantNum, SortType, Filter, Noggt, Trackzs, Hasbjs | reqMarketType,target |
| `fetchPBSampleMore` | 0xd0b5ec | `pb_sample_req`{code,fxtTqflag,fxtWantnum,head,precloseType,sampleType,setcode,zstAll,zstDate} + `pb_sample_more_req`{codeList} | Target+Lang | `HQServ.PBSampleMore`（21） | CodeList, Setcode, SampleType, ZstAll, FxtWantnum, PrecloseType, FxtTqflag, ZstDate | codeList |
| `fetchPBSample` | 0xd0d238 | `pb_sample_req`{code,fxtWantnum,head,sampleType,setcode,zstAll} | Target+Lang | `HQServ.PBSample`（17） | Code, Setcode, Target, SampleType, ZstAll, FxtWantnum | target |
| `fetchPBGetSeat` | 0xd0dda4 | `pbmp_seat_req`{code,head,setcode} | Target+Lang | `HQServ.PBGetSeat`（18） | Code, Setcode | target |
| `fetchPBGetSeatQuery` | 0xd0e8c0 | `pb_getseatquery_req`{head,seatItems} | 6字段完整体；并读 strFuncData["Head"] | `HQServ.PBGetSeatQuery`（23） | SeatItems, Target | target |
| `fetchPBHYStat` | 0xd0f794 | `pb_hystat_req`{blocktype,descOrder,head,iszangsu,needtotalnum,num,pos,retzangsu} + `pb_combhq_req`{code,head,setcode,useOName,wantCol} | Target+Lang；并读 strFuncData["Head"] | `HQServ.PBHYStat`（17） | Needtotalnum, Target, Num, Blocktype, Desc_order, Iszangsu, Retzangsu, Pos, Lang, colIds, WantCol, Setcode, setCodeList, Code, codeList, Name, nameList, UseOName, targetStockList | target |

说明：
- **PB req 消息（构造字段）** 是 Dart 构造调用的命名参数，顺序即字段语义名；Dart 默认值不下发的字段即未列出（如 `req`、`codeRetLast` 的默认 0）。
- **strFuncData 读取键** 是该 `fetchPB*` 方法内以 `strFuncData["键"]` 方式取值的键；空 `—` 表示参数由方法入参/常量给出（页面层传值），不是无参数。
- **ctl** 取自 `ctl_map.json`；`—` 表示目录未登记（见第四节缺口）。


## 二、公共头（PBPublicReqHead）三种实际模板

字段号（Dart BuilderInfo，共 9 个）：1 CharSet / 2 ExHQFlag / 3 Limit / 4 SSOToken / 5 Target / 6 ClientSpecifiedKey / 7 Position / 8 SvrCluster / 9 Lang。

| 模板 | 实际传入字段 | 使用命令 |
|---|---|---|
| **6 字段完整体** | `charSet="1", exHQFlag=0, limit="", sSOToken="", target=<AS_GetTarget()>, lang=tdxGetPBHeadLang()` | `PBTMGPX` `PBTMGTK` `PBFJB` `PBXmlBlock` `PBGetSeatQuery` |
| **精简 2 字段** | 只传 `target`、`lang`，其余保持 proto 默认 | `PBOrder` `PBONEZJLX` `PBXgsg` `PBZST` `PBSymbolFinder` `PBQueue` `PBGbbq` `PBZBCJ` `PBPhfbb` `PBEXTick` `PBTickEx` `PBMiscStr` `PBPzxh` `PBFXT` `PBTipinfo` `PBHQInfo` `PBSdstat` `PBDeepWarn` `PBSample` `PBGetSeat` |
| **3 字段** | `exHQFlag`、`target`、`lang` | `PBQQUnderly2` |

另有一组命令（`MySearch2`、`SYSINFO`、`XmlBlock`、`MultiHQ`、`GetSeatQuery`、`HYStat`）还会读取 `strFuncData["Head"]` 作为原始头覆盖/输入。

> 关键结论：**不能把 6 字段模板套到所有命令**。`PBTMGPX/TMGTK/PBFJB/XmlBlock/GetSeatQuery` 是完整体；其余绝大多数只传 Target+Lang。

## 三、重点方法逐字段还原

### 1. fetchPBDeepWarn（`0xcca738`，构造 `0xccafe0`）
- 构造：`pb_deepwarn_req(head, setcode, itemPos, itemNum, getname, filterCode, hSetcode, code, codeRetLast)`，9 个字段全部有命名参数（此前 schema 缺第 9 项）。
- `schema_733.json` 已补：`optional int32 CodeRetLast = 9;`（BuilderInfo 字段号 9，flag 0x800，与 int32 getname 一致）。
- 字段来源（`strFuncData` 键）：

| # | protobuf 字段 | strFuncData 键 | 默认/转换 |
|---|---|---|---|
| 1 | Head | —（`target`+`lang` 构造） | `getReqTargetTypeByString()` + `hqTargetTransform()`，仅显式传 target/lang |
| 2 | Setcode | `Setcode` | `int.tryParse`，失败 0 |
| 3 | ItemPos | `ItemPos` | `int.tryParse`，失败 0 |
| 4 | ItemNum | `ItemNum` | 缺省 **10** |
| 5 | getname | `getname` | 缺省 0 |
| 6 | FilterCode | `FilterCode` | 字符串，缺省 `""` |
| 7 | HSetcode | `HSetcode` | repeated int32，缺省空列表 |
| 8 | Code | `Code` | repeated string，缺省空列表 |
| 9 | CodeRetLast | `CodeRetLast` | `int.tryParse`，失败 0 |

### 2. fetchPBTMGPX / fetchPBTMGTK（`0xcb31cc` / `0xcb1428`）
- `pb_tmgpx_req{head,setcode,code,num,allpk}`、`pb_tmgtk_req{head,setcode,code,isbuy,fPrice,num}`；**构造均不传 `req`**（字段 0 缺省，不序列化）。
- 字段来源键：`Setcode/Code/num/allpk`（TMGPX）、`Setcode/Code/num/isbuy/fPrice`（TMGTK）；头为 6 字段完整体。
- 命令名 `HQServ.PBTMGPX` / `HQServ.PBTMGTK`，`opts={target}`；目录 ctl 均为 15，但两者**仍未实测出数**（卡在业务参数取值/服务器要求，不再是 req 问题）。

### 3. 多消息命令（一次请求可能先构造包装消息）
| 方法 | 构造消息 | 说明 |
|---|---|---|
| `fetchPBSampleMore` | `pb_sample_req` + `pb_sample_more_req{codeList}` | 先构 `pb_sample_req`，再组 `pb_sample_more_req`；`opts={codeList}` |
| `fetchPBHYStat` | `pb_hystat_req` + `pb_combhq_req` | 先 `pb_hystat_req`，再构造 `pb_combhq_req`（板块/组合行情） |

### 4. 头读取 `strFuncData["Head"]` 的命令
`MySearch2`、`SYSINFO`、`XmlBlock`、`MultiHQ`、`GetSeatQuery`、`HYStat`。这些方法的 `head` 既可能由 `PBPublicReqHead` 构造，也会读取页面传入的 `Head`，重放时需按方法实际参数填。

## 四、getAndParsePb 发送封装（`tdx_pb_utilities.dart`，`0xca7508`）

- `strFuncName = "HQServ:" + 命令名`（**冒号**；与分发处 `HQServ.PBTMGPX` 点号是不同阶段）
- `strFuncData = "Base64:" + base64(pb.writeToBuffer())`
- `strOptParam` 含 `SendSession = HQSession`；个别命令追加选项（`MultiHQ` 有 `reqMarketType`，`SampleMore` 有 `codeList`）
- 存在 `qsid`、`TDX_ZHT_TRADE_LOGIN_STATUS` 条件分支，以及 `PBSample` / `PBSampleMore` / `PBCombHQ` 的特殊处理。
- 分发判断仍是 `HQServ.PBTMGPX`（点号），真正发送名 `HQServ:PBTMGPX`（冒号）——两者不可混用。

## 五、缺口与待确认

| 命令 | 现状 | 缺什么 |
|---|---|---|
| `PBOrder` / `PBTMGPX` / `PBTMGTK` | 目录 ctl=15，构造字段与页面键已还原 | 未实测出数；需真实业务参数取值或真机请求样本 |
| `PBPhfbb` | 目录 ctl=15 | `verified` 为空，未实测出数 |
| `PBQueue` | 目录无 ctl | 需 native 路由或真机抓包确认 ctl |
| `PBQQUnderly2` | ctl=21，已验证可返回 | 该方法内未发现 strFuncData 键，参数为常量/调用方传入（`hasQhqq`） |
| 所有带 `Head` 原始读取的命令 | 已定位键 | `strFuncData["Head"]` 的真实结构需真机样本 |

> 说明：本清单把「App 会怎样构造请求」静态还原到字段级；字段的**具体业务取值**属于页面状态，需要真机 `CacheData.db` / 请求样本或运行时 hook 才能补齐。
