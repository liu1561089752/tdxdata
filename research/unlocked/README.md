# 未解接口解开成果（unlock/unsolved-20261221 分支）

> 更新：2026-12-22 07:30　方法：静态分析（.tap 包解 H5 JS 参数 + catalog/notes 提取 ctl + DEX proto schema）+ 联网实测（`datacenter.call_raw`）

> **登记纪律**：每解开一条立即写入 `registry.json` 并 git commit，防止解开后未登记导致成果丢失。

## 状态统计

| 状态 | 条数 |
|---|---:|
| VERIFIED（实测出数） | **45** |
| CHANNEL_OK（通道通、未出数） | 13 |
| DEAD（定性旧名/服务端无） | **3** |
| **合计条目** | **61** |

> 总盘 105 条「仅登记/未验证」：已解并实测出数 **32 条**（前 16 + 本轮 16），另有 13 条通道通、3 条定性 DEAD（旧名/备用名，已由 v2 或主名替代），**剩余 57 条未验证**。
> 18 条专项目标 + 10 条「105 条未验证」攻坚成果（前轮）+ 本轮 11 条 = registry 40 VERIFIED。其中 2 条为 800 目录外硬遗漏（`gzzt`、`queryCardInfoContainPB`），已正式登记进 `ctl_map.json`。

## 〇-6、第八轮：剩余 89 条攻坚（一）：全量 H5 包解包取参数模板（2026-12-21 22:05–22:35）

> 方法：82 个 H5 插件包（`tdx-*@ver.tap`，80 成功解包 /tmp/alltap，258MB，2772 个 js/json）→ 在 `pagejson/*.json` 抓 `strFuncData.Params`、在 `js/page-*.js` 抓 `$webcall.callTQL(cb, "cmd", params)` 调用形态 → 按模板用小批次（每条间隔 ~4s）`call_raw` 实测。

### 8-1 本轮实测出数（11 条，已入 registry VERIFIED 与 ctl_map verified）

| 命令 | ctl | 形态/参数 | 实测结果 |
|---|---:|---|---|
| `HQServ.PBSample` | 17 | raw PB `0a02280010001a063030323239332001280a30003801`（`Base64:` 前缀同样可） | 987B protobuf：code=002293、pre_close=13.36、**f8=packed 240×float32** 分时价格；库 `get_intraday_samples` 已可调用 |
| `HQServ.PBTickEx` | 17 | 库 `get_ticks("600519",10)`；H5 模板 `{Setcode,Code,Startxh,WantNum,Date,bReverse,headTarget}`（tdx-qjtj@1.18 js） | 10 条逐笔 Ticks |
| `CWServ.ph_jjf10_cwxqy` | 23 | base `["zyzb","510050"]` | **115行×11列** 基金财务指标 |
| `CWServ.ph_jjf10_ccxqy` | **23** | base `["zcpzb","510050","",0,0]` | **10行×6列**；★ctl 勘误 **26→23**（26 实测 connfail，23 出数） |
| `CWServ.ph_jjf10_bxxqy` | 23 | base `["lsjzb","510050",1]` | **20行×5列**（日期/单位净值/累计净值/涨跌/lx） |
| `CWServ.ph_jjf10_reits` | 23 | base `["xmgs","508000"]`（另 `["xmgk",code]`） | **2行×12列** REITs 项目公司信息 |
| `CWServ.ph_jjf10_v2_cc` | 23 | base `["007","510050","",0,0]` | 6行×1列 报告期列表 |
| `CWServ.ph_jjf10_jjgszy` | 24 | base `["001","510050",0]` | 1行×1列 `id="jjjl0000031"`（辅助ID） |
| `CWServ.ph_agf10_cw_zyzbxqy` | 28 | base `["gssh0600519","",""]` | 5行×1列 Tdate；**第1参为内部 jgid**，由 `CWServ.ph_agf10_zxts`(ctl22, `["600519"]`) 行 `['600519','贵州茅台','gssh0600519']` 取 |
| `HQServ.hq_nlp_db` | 18 | **bare** `[{"ReqId":"2000","Code":"510050","FundType":"0","Index":"0","Num":"1000","Sort":"0","Desc":"0","modname":"module_valuation.dll"}]` | 2 结果集（ans/date/time/total/index/num；code/name/close/now/zf/bias/jz_diff/sc）；**base 形态返回 `{}`** |
| `HQServ.FXT` | 12 | **bare** `{"Code":"600519","Setcode":1,"Period":0,"WantNum":20}` | ListHead 10 列、List 20 行（Data/Second/Open/High/Low/Close/Amount/VolInStock/Volume/Settle）；**base 形态空 List** |

### 8-2 通道通但未出数（7 条，registry 标 CHANNEL_OK）

| 命令 | ctl | 参数 | 回包 |
|---|---:|---|---|
| `CWServ.ph_zt_lhb_sy_ggxq_kzz` | 30 | `["00501","","","1","600900"]` | ErrorCode=0，7列骨架 Content 空 |
| `CWServ.ph_zt_lhb_sy_yz` | 24 | `["00101","2026-10-30",5,1,1]` | ErrorCode=0，9列骨架空 |
| `CWServ.ph_tdxdatacenter_hsgt_v3_ggxq` | 38 | `["001","600519",0,0]` / `["004","600519","1","20"]` | ErrorCode=0，1×1 null / 空骨架 |
| `CWServ.ph_jjzt_lofjjfl` | 24 | `["002","200101"]` | ErrorCode=0，骨架含 SC 等，Content 空 |
| `CWServ.ph_jjzt_jjgspk` | 23 | `["001","","","","510050",3]` | ErrorCode=0，10列骨架空 |
| `CWServ.ph_sjscjj_gpxj` | 23 | `["510050_00101_","0","","0"]` | ErrorCode=0，列 `bgq` 空 |
| `CWServ.phbkf10_zj` | 19 | `["00104","880001"]` | ErrorCode=0 空 |

### 8-3 本轮失败/待调记录（未登记成果）

- `-1002 参数错误`（ctl 存在、参数形状不对）：`ph_agf10_zg_zjy`(23)、`ph_agf10_cw_zyzbxqy_djd`(31)、`ph_sjscjj_jjsx`(22)。
- `connfail`（PB 回包为空被掐）：`ph_jjf10_ccxqy` ctl26/25（**23 才对**）、`ph_agf10_cw_zyzbxqy` 首次。
- `ErrorCode=0 但 Content 空`：`ph_jjf10_jjjlzy`(24)、`ph_agf10_zg_zjy` 各参、`ph_zt_lhb_sy_*` 其它参数。
- PB ctl=15（raw PB，按 32 个 fetchPB 构造）：`PBOrder/PBTMGPX/PBTMGTK` 返回空回包（0 blob）；`PBZBCJ` 返回 83B 骨架（仅列名/Attach，无数据）。

### 8-4 可复用经验

1. `pagejson/*.json` 的 `strFuncData.Params` 是**真实调用模板**（含 `#date#`/`@code@` 占位符），`js/page-*.js` 的 `callTQL(cb, "Cmd", params)` 给出实际形态。
2. 同一命令在不同子页常多形态（如 `ph_jjf10_reits` 的 `xmgs`/`xmgk`；`ph_jjf10_cwxqy` 的 `zyzb` 与其它首参）。
3. F10 类命令参数常要**内部 id** 而非股票代码（jgid `gssh+code`、基金 `510050` 直接用）。
4. H5 的 `$webcall.callTQL`：CWServ 且 params 为数组 → `{"Params":arr}`；其余原样；数组/对象未带 `tdxPageID` 时 H5 会自动补 `tdxPageID:"_Base64"` → 对应服务端 **bare** 形态。
5. 实测要小批次 + 每条间隔 ~4s，避免 ConnectionFailed（多轮重试可成功）。

### 8-5 续测（22:40–23:00，再解 5 条）

| 命令 | ctl | 形态/参数 | 实测结果 |
|---|---:|---|---|
| `HQServ.hq_nlp_abnormal_gold` | 29 | **bare** `[{"ReqId":"2044","sortTpye":"38","sort":"1","page":"0","pageSize":"40","modname":"mod_abnormal_gold64.dll"}]`（tdx-card-zdgz@1.01 page_footbar_ydjj.js） | **41行×39列** 异动个股（2结果集） |
| `HQServ.hq_nlp_app_peg` | 23 | **bare** `[{"ReqId":"200316","safeScore":"60","Page":"0","PageSize":"20","SortType":"1","Desc":"1","modname":"mod_peg.dll"}]`（tdx-card-qsxg@1.02 page_qsqd.js） | **11行×10列**（code/market/name/chosen_date/growthFromChosen/maxRetracement/shiftOut_*/safeScore） |
| `HQServ.hq_nlp_app_gxd` | 23 | **bare** `[{"ReqId":"2000","BeginDate":"2026-05-01","EndDate":"2026-12-21","Code":"600519","Market":1,"modname":"mod_gxd.dll"}]`（tdx-qjtj@1.18 qjtj-kx-index.js，键名大写） | **1行×33列** 个股信号 |
| `CWServ.ph_jjf10_xsjj` | 22 | base `["510050"]`（tdx-f10-jj@1.87 page-jj-index.js） | **21行×4列**（2结果集，N001/hydm/N002/N003） |
| `HQServ.SymbolFinder` | 21 | **bare** `{"CodePrefix":"6005","Offset":0,"MaxCount":10,"HaveAB":1,"HaveQH":0,"HaveHK":0,"HaveUS":0,"HaveAllOther":0}` | ListHead 6列（Setcode/Code/Name/Spell/Addr/BelongHY）+ **List 10行**；base 形态 List 空 |

续测通道通（CHANNEL_OK）：`CWServ.app_keyboard_gg`(24, `["600519","1","",20]` 6列空)、`CWServ.ph_jjzt_etf_sx`(23, 12空串→2空表；`[]`→-1005)、`CWServ.ph_datacenter_zdt_ggzdfx`(33, `["dzsjz","600519",1]` 9列空)、`CWServ.ph_zt_lhb_sy_ggxq_bg`(29, 7列空)、`CWServ.ph_tdxdatacenter_dzjy_yybxq`(36, `["001","","",0,0]` 2列空；`["007","贵州茅台","",1,20]`→-1005)、`CWServ.ph_zx_cjrl_new`(23, `["00101","2026-12-19",0]` 表1 7列空/表2 TDate回显)。

续测失败：`ph_agf10_cw_zyzbxqy_djd`(31, `["gssh0600519"]`→-1002)、`HQServ.PBSymbolFinder`(23, bare→connfail / base→`{}`)、`HQServ.CalcDate`(17, raw PB `0a02280010e5d2d409`→空回包)、`HQServ.hq_nlp_outer_live`(26, bare→0 blob)、`HQServ.hq_nlp_ds_tcihq`(24, base `{"ReqId":"201701","code":"47|IF2611","modname":"mod_ds_tcihq.dll"}`→4列骨架空表)。

### 8-6 E 类 3 条定性 DEAD（2026-12-22 07:20–07:35）

> 方法：先在 80 个 H5 包里核对独立调用点（排除子串误命中），再借同功能 v2/子命令的参数模板小批量实测，并带同日对照。

| 命令 | ctl | 静态证据 | 实测（2026-12-22） | 定性 |
|---|---:|---|---|---|
| `CWServ.ph_tdxdatacenter_tfp` | 29 | 7.33 H5 独立调用 **0 次**（19 次命中全是 `tfp_v2*` 子串）；v2 家族 10 条（ctl 32/35-38）已全部实现 | `["0"]~["3"]`→ErrorCode=0 空表（旧测）；套 `tfp_v2_bg` 模板 `["00106","1","20","N006","1"]`→**-1005 查库失败** | **DEAD**（旧名，已由 v2 替代） |
| `CWServ.ph_tdxdatacenter_cgfx` | 30 | 7.33 H5 独立调用 **0 次**（命中全是 `cgfx_*` 子命令，16 条）；`page_jgzc_dhy.js` 的 jgzc 模板为 `["#in_flag1#","#in_date#",#curPage#,#sortNum#,#sortType#]` | ctl29→-1002、ctl30→-1005（旧测）；套模板 `["1","2026-09-30",1,"szbh",1]`→**-1005 查库失败** | **DEAD**（旧名，已由 `cgfx_*` 替代） |
| `HQServ.hq_nlp_outer_live` | 26 | retreng `page_home.json`/`page_detail.json` 共 5 处引用，**全部是 `strFuncName1`**，主 `strFuncName` 均为 `HQServ.hq_nlp_app_hundred_high`；82 个 H5 包无任何 JS 读取 `strFuncName1` | ctl26 bare/base/b64（ReqId 2045/2050）→**0 回包**；ctl32 bare→**ConnectionFailed**；**对照**：`hundred_high` ctl32 bare date=20261221→ErrorCode=0 `total_num=102/add_num=39` + 100 行个股 | **DEAD**（备用名，主名已实现） |

> 结论：E 类不是参数没找对——同形态/同 modname/同日期下主名 `hundred_high` 正常出数；三条均为 7.33 端不再作为主请求发出的旧名或备用名，服务端不再返回数据。

## 〇-5、第七轮：外部 AI 反馈核实 + 32 个 fetchPB 请求构造还原（2026-12-21 21:45–21:55）

> 输入：外部 AI 阅读第六轮交付 ZIP 后的分析。逐条以 Dart 反汇编原文复核，不把推断当结论。

### 核实结论（全部有文件出处）

| 外部 AI 说法 | 核实结果 |
|---|---|
| `fetchPBTMGPX`/`fetchPBTMGTK` 构造不传 `req`（0xcb35a4 / 0xcb18d0） | **属实**。方法入口 0xcb31cc / 0xcb1428，构造调用点一致；`pb_tmgpx_req{head,setcode,code,num,allpk}`、`pb_tmgtk_req{head,setcode,code,isbuy,fPrice,num}` 命名参数中无 `req`。 |
| `pb_deepwarn_req` 漏字段 9 `CodeRetLast` | **属实**。`protocol_feature.pb.dart` BuilderInfo 注册字段号 9 `CodeRetLast`（flag 0x800，与 int32 `getname` 同类型），构造函数参数含 `codeRetLast`。**已补入 `schema_733.json`**（现 9 字段）。 |
| `fetchPBDeepWarn` 从 `strFuncData` 读 8 个键，ItemNum 缺省 10 | **属实**。键：`Setcode/ItemPos/ItemNum/getname/FilterCode/HSetcode/Code/CodeRetLast`；0xccaa54 `movz x0,#0xa` 为 ItemNum 缺省 10；Setcode/CodeRetLast 经 `tryParse` 失败回退 0；FilterCode 缺省 `""`；HSetcode/Code 缺省空列表。 |
| 公共头不统一，不能套一份 9 字段模板 | **属实**。三种实参模板：6 字段完整体（`PBTMGPX/PBTMGTK/PBFJB/PBXmlBlock/PBGetSeatQuery`）、Target+Lang 精简版（其余绝大多数）、ExHQFlag+Target+Lang（`PBQQUnderly2`）；另有 6 个命令读 `strFuncData["Head"]`（`MySearch2/SYSINFO/XmlBlock/MultiHQ/GetSeatQuery/HYStat`）。 |
| `getAndParsePb` 封装含 `HQServ:`/`Base64:`/`SendSession=HQSession`，有 qsid、`TDX_ZHT_TRADE_LOGIN_STATUS`、`PBSample/PBSampleMore/PBCombHQ` 特殊分支 | **属实**。`tdx_pb_utilities.dart` 0xca7508 内均可定位。分发用点号 `HQServ.PBTMGPX`，发送用冒号 `HQServ:PBTMGPX`。 |

### 新增成果：`pb_request_builders.md` / `.json`
- 解析 `request_pb.dart` 的 **32 个 `RequestPb::fetchPB*` 方法**：入口地址、构造的 `*_req` 消息与命名参数、公共头模板、发送名+ctl、`strFuncData` 读取键、`getAndParsePb` 额外选项。
- 覆盖状态：29 个在 `ctl_map.json` 已有 ctl 且 `verified`；缺口仅 4 个：`PBQueue` 无 ctl；`PBOrder/PBTMGPX/PBTMGTK/PBPhfbb` 有 ctl=15 但未实测出数（业务参数/真机样本问题）。
- 多消息命令：`PBSampleMore` 先构 `pb_sample_req` 再组 `pb_sample_more_req{codeList}`；`PBHYStat` 先 `pb_hystat_req` 再 `pb_combhq_req`。

### 同步修正
- `/workspace/逆向材料/schema_733.json`：`pb_deepwarn_req` 加 `CodeRetLast=9`（zip 内同名文件一并更新）。
- `registry.json`：`HQServ.PBDeepWarn` 证据/参数更新为 9 字段。

## 〇-4、第六轮：Blutter 恢复 Dart 组帧层 + libxloader PLT 精确定位（2026-12-21 21:25–21:36）

> 承接外部 AI 的二进制分析：核实并修正 2 处、用 Blutter 分析 libapp.so 成功（Dart 3.6.1）。

### 核实与修正
- `libTdxAndroidCore.so` RW 段 0x1c21090 = **28.13 MiB**（此前误记 470MB，已改；Dart AOT 在 libapp.so）。
- `schema_733.json` 补 `PBPublicReqHead` 1-7（DEX）+ 8 SvrCluster / 9 Lang（Blutter 的 Dart BuilderInfo），共 **73 消息**；`PBPublicAnsHead` 4 字段 DEX 与 Dart 一致。
- INIT_ARRAY 56B = 6 个 `R_AARCH64_RELATIVE` 入口(0xd97c/d9e0/dad4/dbc8/dc14/dc2c)+1 空槽。

### libxloader.so PLT 解析（手工走 ELF PT_DYNAMIC，绕过被裁剪的节区头）
- `inflateInit2_` 唯一调用点 **0x6ff70**：`strm=x21+8, windowBits=-15(raw deflate), version="1.2.7"@0xb6410, stream_size=112`。
- `inflate` 唯一调用点 **0x70654**（flush=2 Z_SYNC_FLUSH）；同函数 `crc32` @0x70688/0x70724；`inflateEnd` @0x6e9b4/0x6ea6c/0x6fdd4；`fread` @0x6dd98 等聚在 0x6e000–0x70800。
- **解密后是裸 deflate 流（无 zlib 头 0x78），不要按 0x78 判 zlib**。

### Blutter（libapp.so, Dart 3.6.1）关键发现
- `request_pb.dart::RequestPb::fetchPBTMGPX` @0xcb31cc：构造 pb_tmgpx_req 只用 5 个命名参数 `head/setcode/code/num/allpk`，**不设 req**（同样 `fetchPBTMGTK` 无 req）→ req=0 不序列化，之前调 req 方向作废。
- Dart `PBPublicReqHead` 9 字段：1 CharSet/2 ExHQFlag/3 Limit/4 SSOToken/5 Target/6 ClientSpecifiedKey/7 Position/8 SvrCluster/9 Lang。
- `fetchPBTMGPX` 公共头取值：charSet="1", exHQFlag=0, limit="", sSOToken="", target=AS_GetTarget(), lang=tdxGetPBHeadLang()（Dart 栈位反推，命名参数槽位与语义逐项吻合）。
- `getAndParsePb`：strFuncName=`"HQServ:"+名`（冒号），strFuncData=`"Base64:"+base64(pb)`，strOptParam=`{SendSession:"HQSession"}`；ctl 数值不在 Dart 层（native 路由）。
- 用 Dart 一致 body（不设 req）实测 ctl=15 仍空（target 0/2/4/8、lang 多值都试过）→ 卡在业务参数 Setcode/Code/num/allpk 取值或 ctl，不是 req。

### 交付
- `Blutter恢复_Dart组帧层分析.md` + `Blutter输出_关键dart/`（6.5MB：request_pb.dart 等 9 个文件）已并入 `通达信7.33_逆向材料_交付AI.zip`（24MB）。

## 〇-3、第五轮：全 SO 身份识别与方向纠正（2026-12-21 21:10–21:15）

> 依据外部 AI 建议，对全部 arm64 SO 做字符串交叉扫描 + payload 熵分析，纠正了两个关键方向错误。

### 方向纠正（重要）
1. **加固壳真正 loader = `libxloader.so`**（含 `enc.mf`/`fake_classes`/`BaseDexClassLoader`/`res.data`，依赖 `libz.so` 有 inflate）。`libmsaoaidsec.so` 只是 MSA OAID SDK，不是解密器——上一轮判断错误。
2. **protobuf 组帧层 = `libTdxAndroidCore.so`**（29MB，含 google::protobuf runtime 符号、整套 `tdxmobile::pb_*` 类、`CStkIo::SetTmgpxReq/SetTmgtkReq`），不是 `libTdxHqCtrl.so`（后者只是 Flutter wrapper）。
3. `libTdxAndroidCore.so` 节区头被清空，RW 段 0x1c21090 = 28.13MiB（不是可执行段，Dart AOT 在 libapp.so）；llvm-objdump 因节区头缺失无法直接反汇编，需 Ghidra 按程序头手动建段（RX 0x0-0xb3000 / RW 0xb7000-0x1cd3090）。

### payload 熵分析
- enc.mf 313805B 熵 7.2677（弱加密/压缩，非满熵）；res.data 547B 熵 7.2077 含 `6f56cf` 重复模式（疑似 XOR）；key_material.txt 1984B 熵 7.9066（强随机器材）。

### 关键函数/日志坐标（已导出材料供外部 AI 深入分析）
- `CStkIo::SetTmgpxReq`、`SetTmgtkReq`、`SetHkSeatReq` 等 mangled 符号在 rodata。
- 日志 `HQREQ_GETDEEPWARNDATA=setcode:%d=filterCode:%s`、`WNum:%d=TNum:%d=RNum:%d=lParam:%d`。
- 材料导出到 `/workspace/逆向材料/`（9 个文件，70MB）；更新求助提示词指向正确目标。

## 〇-2、第四轮：代码分析驱动（2026-12-21 21:00–21:20）

> 用户要求：停止盲猜参数，先做代码分析、分析出实质内容再测。本轮严格执行。

### 工具与材料
- 下载 jadx 1.4.7，反编译 classes.dex（37MB）。
- **关键发现：classes.dex 是娜迦加固壳**（`com.Proxy`/`com.Install`/`com.appsec`，仅 32 个类），真业务 DEX 由 native 从 `assets/meta-inf/enc.mf` 运行时解密 → 静态反编译看不到业务逻辑。
- 复用 `extract_protocol_mp_schema.py` 适配 7.33（DEX SHA `ce5ac1c2…`，`protocol_mp.proto` @ `0x210cb50`），**完整恢复 71 个 PB 消息 schema（已由 DEX 补提 PBPublicReqHead/PBPublicAnsHead，共 73 个）** + 公共头 `PBPublicReqHead{CharSet,ExHQFlag,Limit,SSOToken,Target,ClientSpecifiedKey,Position}`。

### 决定性验证：schema 与真机 wire 逐字段吻合
- `pb_tick1_req`（8 字段）与真机抓包验证的 `PBTickEx` wire **逐字段完全吻合**（f2=Code/f3=Setcode/f4=Date/f5=Startxh/f6=WantNum/f7=HasAttachInfo/f8=bReverse）。
- 这证明恢复的 schema 是真实协议定义，可直接用于构造请求。

### 新解开：PBDeepWarn（ctl=0x13）
- 用 `pb_deepwarn_req` schema 逐字段对照 `raw_args.json` 真机抓包参数，构造 `Head+Setcode+ItemPos+ItemNum+getname`。
- 实测 `Setcode=1,ItemNum=50` → 3300B；响应 = base64(protobuf)，解出 20 条异动预警（f2 重复条目含股票代码 603282/603341… + 排名 + warnatom 嵌套价格/成交量）。

### 静态分析到顶的边界（诚实记录）
- `PBTMGPX`/`PBTMGTK`/`PBOrder`/`PBBatchZS` 等：schema 字段已恢复，但 protobuf 的 `req`/ctl 取值来源在 **native wrapper**（`IO_SetTmgpxReq` 等）和 **Flutter/Dart 组帧层**。
- llvm-objdump 反汇编 `IO_SetTmgpxReq`(@0x91e18)：wrapper 只做 GBK→UTF-8 + JSON 键值读取后回调，不含 protobuf 序列化立即数 → 组帧逻辑不在 native 层。
- notes49 结论：不能仅凭 `Num` 与 `pb_tmgpx_req.num` 同名就认定已完成协议映射。req 值来源未恢复。
- 结论：**这三障碍需脱壳（拿真 DEX/Dart）或真机请求体，非纯静态可解**。已写求助提示词。

## 〇、第三轮：105 条「未验证」攻坚（2026-12-21 20:45–21:00，新解 10 条）

> 策略：从全量清单 105 条「仅登记/未验证」中，按 parameter 线索充足度分级，优先攻有 notes 实跑/pcap/tap/DEX proto 证据的命令。

| 命令 | ctl | 参数 | 结果 | 来源 |
|---|---:|---|---|---|
| `ph_tdxdatacenter_cb_tjcb` | 33 | `["001","605006",""]` | 6行×4列财报报告期清单 | gap/datacenter.md |
| `ph_tdxdatacenter_dzjy_kzzxq` | 36 | `["002","123076","0",0,0]` | 8行大宗交易个股详情 | ctl-from-cap1030.json |
| `ph_agf10_gzfx` | 22 | `["603028","1Y","PE"]` | 242行估值日频序列 | gap/datacenter.md（笔记说 call 形态是错的，base 就通） |
| `ph_zt_lhb_sy_yzxq` | 26 | `["00402","","","",""]` | 1行游资详情 | notes48（游资名传空，传具体名反而 -1002） |
| `ph_tdxdatacenter_tjcb_cwfx_cwbhqs` | 42 | `["00101","600519","2026-09-30"]` | 1行财务变化排名 | notes33 + gscb tap js |
| `ph_tdxdatacenter_tjcb_zyyw` | 35 | `["00101","600519","2026-09-30"]` | 3行主营构成 | 同上 |
| `ph_agf10_slsqy` | 23 | `["600519"]` | 1行个股 F10 风险提示 | 批量参数模板扫出 |
| `HQServ.PBQQUnderly2` | 21 | 裸 protobuf `0a04100128011800` | 226B / 9 个 ETF 标的 | notes19 期权链 |
| `HQServ.PBQQMonth` | 18 | 裸 protobuf base+code | 54B / 4 个月份 | notes19 期权链 |
| `HQServ.PBQQTXCode2` | 20 | 裸 protobuf + 月份 + width | 670B T 型报价链 | notes19 期权链；**期权三步链闭环** |

### 剩余 95 条的分类（未攻克，非「未实现」）

- **结构性缺口（约 115 条，与 105 有重叠）**：notes33 §27.6/27.9 真机注入探针证明，这批命令在 App 内返回与瞎编名字同款的「104 通讯错误」= **App 根本没实现**，无论怎么点 UI 都抓不到合法请求体，PC socket 盲扫无解。
- **需真机请求体**：notes33 §27.7 在用户真机 `CacheData.db` 找到 890 组真实请求体（121 命令），但**该文件未同步到本环境**。若能提供 `dev_cache_reqs.json`，可用真实 body 回打，命中率会大幅提升。
- **空表/参数未定**：`tfp`/`yjyg`/`jqrd` 等命令通（ErrorCode=0）但当期无数据；`jjf10_*`/`jjzt_*` 家族多为 -1005 数据库执行失败或 -1002 参数错。
- **ctl 待真机修正**：notes33 发现 20 条 H5 推算 ctl 全差 +1（如 `PBBatchZS 0x11→0x12`），服务器对空 body 容错宽无法反证，需 App 实发值。

## 一、第二轮：专项 18 条中本轮新解开（9 条，2026-12-21 20:20–20:40）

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
