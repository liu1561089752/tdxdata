# tdxdata v0.4 系统架构设计 + 任务分解

> 角色：架构师（高见远）　输入：`docs/prd-productization-v0.4.md`（P0 11 / P1 8 / P2 4，验收 10 项，待确认 5 条）
> 仓库：`/workspace/tdxdata`（`main`=e77ecae / `unlock/unsolved-20261221`=965ae62）
> 语言/栈：简体中文；Python 3.10+ 语法下限；纯标准库（`dependencies = []`）；pytest 离线；setuptools 打包
> 说明：本文所有数字均已在本地实测复核（命令与结论见 §0）。**不新增除本文档之外的第二个文件**（图内嵌，不另存 `.mermaid`）。

---

## 0. 输入核实摘要（可复核）

| 核实项 | 实测结论 | 核实方式 |
|---|---|---|
| `ctl_map.json` | main **800** 条 / `verified` 布尔 **537**；unlock **802** 条 / **546** | `json.loads(git show <ref>:...)` 后统计 |
| 键集合差异 | main⊄unlock：**main 独有键 0**；unlock 独有 **2**（`CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt`、`DataAggregation.queryCardInfoContainPB`） | 集合差 |
| `verified` 布尔差异 | unlock 多 10 条、main 独有 1 条（`HQServ.hq_nlp_outer_live`，DEAD 后取消 verified） | 集合差 |
| 同键字段变化（main→unlock） | `ctl` 4 条、`form` 8 条、`params` 2 条、`note` +21、`verified` 字段 1 条仅 main 有 | 逐键比对 |
| `form` 取值分布 | main `{base:786, call:11, bare:3}`；unlock `{base:779, call:12, bare:10, **pb_raw:1**}`（`HQServ.PBSample`） | Counter |
| `dead_cmds.json` | 37 → **40**（+3，与 registry 3 DEAD 完全一致） | 键集合 |
| `verified.json` | 两分支均 **421**（未变） | len |
| `form_measured.json` | 20 → **21**（+`CWServ.ph_agf10_rdtc_bkztdb`: `call`） | 键集合 |
| `pb_specs.json` | 命令条目 19 → **21**（+`PBGPTips`/`PBSYSINFO`，**且这两条没有 `kind` 字段** → `pb_api._load_specs()` 会**静默跳过**）；`未打通` 4 → 2（`{PBDeepWarn, PBZSTDDE2}`） | 逐键比对 |
| `pb_specs["HQServ.PBDeepWarn"]` | **为 `null`**（unlock 未写条目）→ 必须补 `kind` | 取值 |
| `products.json` | `products` **502** / `pb_products` **40**；`products` 内部有 2 条 cmd 重复（`CWServ.ph_zt_lrzt_lrtj_zrt`、`CWServ.ph_agf10_zp`，历史遗留，不动） | dict 统计 |
| 45 VERIFIED 落点 | 5 条已在 `products`（`hk_rqb`/`zttz_xqy`/`dsjxy`/`queryKxdz`/`queryRecommendedKeywords`）；7 条已有具名方法；**33 条需新增** | 见 §3 |
| 合并后 ctl 冲突（产品表 vs 合并目录） | 1 条：`queryRecommendedKeywords` 41→**42** 必须同步进 `products.json`，否则 `tests/test_registry_consistency.py` 红；4 条 `JNLPSE:*` 冒号形态本就缺席目录（既有豁免，不动） | 全量比对 |
| 13 CHANNEL_OK | 全部已在 `ctl_map`（ctl 可查）；其中 **7 条**历史 `verified:true`；全部不在产品表 | 逐条 |
| 45 VERIFIED 中的 6 条 `verified` 布尔缺失 | `tjcb_sy`/`gzzc_ggxq_gzzs`/`queryBigDataEffect`/`queryRecommendedKeywords`/`agf10_slsqy`/`phbkf10_cpbd` | 逐条 |
| 工具链 | pytest 9.2.0、setuptools 84.2.1、wheel 0.48.0、**无 `build` 模块**；`python3 -m pytest tests/test_ctlmap.py -q -p no:pylama` 通过 | 实跑 |
| `tools/gate.py` | 可跑（`--list` 11 条正常）；`EXPECT_PRODUCTS = 502` 硬编码、第 3 条判据文案写死 "502" | 实跑 |
| `ctlmap.stats()` 缓存风险 | `tests/test_ctlmap.py` 用 monkeypatch 清 `_verified_cache` 等断言 `stats()`（如 `verified_rows == 0`）→ **不给 stats 加 memo** | 读测试 |

**结论**：PRD 的合并口径（802/546/40/21）与本地实测**完全一致**；PRD 预估的「`products` 约 535 / `pb_products` 约 48」需要按 §3 对账表收敛为 **525 / 50**（差 10 的原因：7 条已有具名方法不重复登记 + 10 条是 PB/bare 通道不走 `get()` + 1 条 `phbkf10_cpbd` 归入新表产品）。该偏差列入 §10 待明确第 1 条。

---

# Part A 系统设计

## 1. 总体架构与重构目标

### 1.1 分层（不变的部分 + v0.4 增补）

```
tdxdata/                       ← 公开面（__all__ 只增不减）
├─ __init__.py                 公开导出（Client / models / errors / ctlmap / capabilities / caching / invariants…）
├─ client.py        [v0.4 目标 ≤500 行]  门面：Client 生命周期 + 诊断 + **模块级私有名再导出**
├─ _client/         [新增私有包]        Client 的实现体（8 个 mixin 模块，见 §1.2）
├─ aio.py                       AsyncClient 镜像（方法集必须 == Client 公开名，见 §9 红线）
├─ models.py / errors.py / enums.py / symbols.py / series_kinds.py / timeliness.py / capabilities.py
├─ domains.py                   17 个数据域 + domain_of()
├─ caching.py / calendar.py / master.py / indicator.py / limits.py / invariants.py / _deprecation.py / _docgen.py
├─ data/products.json           **产品表**（表格型：get()）502 → 525
├─ sections/                    语义层（仅"有逐列证据"的列映射）：boards/f10/finance/flow/macro/mapping/pb_channels/xdxr
└─ _engine/                     协议层（不动公开面）
   ├─ session.py / datacenter.py / transport.py / pacer.py / pb.py / pb_api.py / hq_pb.py / hq_extra.py / hq_classic.py / envelope.py / zliblimit.py / cache.py
   └─ catalog/                  ctl_map 802 / verified 421 / dead 40 / form_measured 21 / pb_specs 22 / page_cmd_params 477 / raw_args 37 / revived_cmds 147
                                **+ channel_ok.json（新增，13 条）**
```

v0.4 的**结构性新增只有三处**：`_client/` 私有包（拆 `client.py`）、`catalog/channel_ok.json`（13 条负面能力留痕）、`tools/bench.py` + 3 个对账/校验脚本。**45 条新产品不进 `client.py` 堆分支**（PRD P0-10），全部由数据驱动。

### 1.2 `client.py`（3904 行）拆分方案

**方案：模块级 mixin + 门面类**（不用组合、不用「函数表」跳板）。
理由：① 方法名与签名**在类上原样存在**（`inspect.signature`/`dir()`/`getattr_static` 与现在等价，`tools/gate.py` 第 11 条 docstring 门禁照跑）；② `tests/test_aio_parity.py` 用 `dir(cls)` 比方法集，mixin 天然满足；③ 不需要把 `self` 传一圈；④ 私有模块名以 `_` 开头，不影响 `tdxdata.__all__`（`packages.find` 的 `include=["tdxdata*"]` 会自动收进 wheel，无需改 pyproject）。

| 新文件（相对路径） | 内容（**逐个方法名**） | 行数预算 |
|---|---|---:|
| `tdxdata/client.py` | 门面：`__all__=["Client"]`；`class Client(_DcApiMixin, _CatalogMixin, _GuardMixin, _StateMixin, _PipelineMixin, _KlineMixin, _QuotesMixin, _SectionsMixin)`；`Client.__init__`（签名一字不改）；`close/__enter__/__exit__/__repr__`；`capabilities/rate_stats/timeliness`；`set_default_date/_warn_if_date_stale/_PLACEHOLDERS/_DEFAULT_DATE_MAX_AGE_DAYS`；**再导出**所有被测试引用的旧模块级私有名 | ≤ 520 |
| `tdxdata/_client/__init__.py` | 私有包标记 + 内部 import 顺序说明（不导出公开名） | ≤ 30 |
| `tdxdata/_client/catalog.py` | `_CATALOG`、`_catalog()`、`_templates()`、`_load_products()`、`_filter_products()`、`products()`、`pb_products()`、`domains()` | ≤ 240 |
| `tdxdata/_client/guard.py` | `_NO_PARAMS`、`_DEAD_SNAPSHOT_DATE`、`_PROBE_OK_HINT`、`_EMPTY_CONTAINERS`、`_catalog_total()`、`_cmd_params()`、`_near_cmd_hint()`、`_check_dead_cmd()`、`_check_empty_slots()`、`_check_cmd_prefix()`、`_pace()`、`_note_limited()` | ≤ 340 |
| `tdxdata/_client/state.py` | `_ensure()`、`_live_session()`、`_drop_session()`、`_session_host()`、`_pb_host()`、`_map_independent()`、`_clock_obj()`、`_now()`、`_snapshot_status()`、`_probe_quote_time()`、`_prev_trade_date()`、`_record_call()`、`last_call`、`_prov_from()`、`_local_clock_note()`、`_check_symbol()`、`_check_quote_symbol()` | ≤ 400 |
| `tdxdata/_client/pipeline.py` | `_FetchSpec`、`_fetch()`、`_cache_set()`、`_stamp_table()`、`_finish_series()`、`_finish_table()`、`_make_table()`、`_ragged_note()`、`_NO_AS_OF_DC` | ≤ 430 |
| `tdxdata/_client/dc_api.py` | `call()`、`call_cmd()`、`call_pb()`、`_get_with_params()`、`get()`、`_describe_product()` | ≤ 560 |
| `tdxdata/_client/market_kline.py` | `get_bars`、`_fetch_bars`、`get_breadth`、`_period_str`、`get_minutes`、`get_futures_bars`、`get_ticks`、`_collect_ticks`、`_tick_from_row`、`get_indicators`、`get_price_limits`、`_indicator_columns` | ≤ 640 |
| `tdxdata/_client/market_quotes.py` | `get_quotes`、`get_name`、`get_block_data`、`get_block_rows`、`get_samples`、`get_intraday_samples`、`get_board_stat`、`option_underlyings`、`option_months`、`get_option_chain`、`get_market_page`、`get_universe`、`iter_universe` | ≤ 780 |
| `tdxdata/_client/sections_api.py` | `get_finance`、`get_f10`、`get_xdxr`、`get_boards`、`board_page`、`get_board_members`、`get_capital_flow`、`get_market_breadth`、`get_market_stat`、`get_price_distribution`、`get_gbbq`、`get_auction`、`get_ipo_calendar`、`get_stock_capital_flow`、`get_order_book`、`get_history_ticks`、`get_intraday_dde`、`get_stock_tips`、`get_intraday_signals`（全部委托 `sections/*` 或 `_engine/hq_extra`，**每个方法体 ≤1 行委托 + docstring**） | ≤ 330 |
| `tdxdata/_client/helpers.py` | `_peer_reset`、`_INTRADAY`、`_IND_DEFAULTS/_IND_NAMES`、`_RESET_CODES`、`_hhmm`、`_bar_as_of`、`_parse_stamp`、`_breadth_unknown_msg`、`_f`、`_i`、`_num_or_none`、`_quote_from_page_row`、`_quote_from_row`、`_tick_from_row`、`_vol_kind`、`_vol_to_hand`、`_stamp`、`_adjust_code`、`_ADJUST_CODE/_ADJUST_NAME`、`_PERIOD_STR/_PERIOD_DEAD/_NOT_IMPL`、`_CAP_FIELD`、`_fill`、`_sub_val` | ≤ 620 |

**兼容硬约束（必须逐条满足，否则回归）**

1. `from tdxdata.client import Client` / `tdxdata.client._fill` / `tdxdata.client._hhmm` / `tdxdata.client._quote_from_row` / `tdxdata.client._INTRADAY` / `tdxdata.client._make_table` / `tdxdata.client._catalog` 等**全部仍可用** → `client.py` 末尾做显式再导出（`from ._client.helpers import _fill, _hhmm, _quote_from_row, ...`），不靠 `__getattr__`。
2. `Client.__module__ == "tdxdata.client"`、`Client.__qualname__ == "Client"`；`Client.__new__(Client)` 的裸对象用法（`tests/test_core.py:252`、`test_calendar.py`、`test_caching_policy.py` 等）必须继续成立 → **mixin 里不许写 `__post_init__`/`__slots__`**，所有状态仍在 `__init__` 里初始化。
3. monkeypatch 目标不得搬家：测试 patch 的是 `client._timeout/_host/_pacer/_clock`、`Client._make_table`、`Client._period_str`、`Client._quote_from_row`、`Client._probe_quote_time` —— mixin 方法从 `Client` 上解析得到，patch 生效。
4. 拆分过程中**禁止**顺手改行为/改文案/改默认值；每个搬迁批次（下 §8 D 组）必须整批测试全绿后再进下一批。

### 1.3 `sections/` 与产品表的分工；新模块命名（**v0.4 决定：不新增 sections 模块**）

- `products.json` 管「**能不能取到、参数怎么写**」（数据驱动，`get("name")` → `Table`）；`sections/*` 管「**列是什么含义**」（语义层，需要逐列证据）。
- 45 条新条目的 registry 只给了 `行数 × 列数` 与少量列名（`N001/N002`、`t001/t002`），**没有逐列语义**。按仓库红线「拿不准含义的列只留 raw，不许硬造字段名」，v0.4 **不加任何 typed section**。
- **预留命名（写进本文档与 `sections/__init__.py` 注释，未来有列义证据时按此落地）**：
  | 未来模块 | 覆盖 | 触发条件 |
  |---|---|---|
  | `sections/fund_f10.py` | `jjf10_*` 7 条（基金 F10：财务指标/持仓占比/历史净值/REITs/报告期/基金公司/基金经理/现金流） | registry 或 `page_cmd_params` 给出逐列语义 |
  | `sections/nlp.py` | `hq_nlp_db` / `hq_nlp_app_peg` / `hq_nlp_app_gxd` / `hq_nlp_abnormal_gold` | 同上 |
  | `sections/pb_misc.py` | `PBMoreGPData`（管道文本）/`PBDeepWarn`（嵌套 protobuf）/`FXT`/`SymbolFinder`/`PBSYSINFO`/`PBGPTips` | 同上（需先写解码器） |
- `sections/pb_channels.py`（已有 10 通道）**不动**，只补注释指向 §3 中"已有具名方法"的 7 条。

### 1.4 判定树（机械规则，供本批 + 后续新增条目复用；写进 `docs/productization-mapping-v0.4.md`）

```
一条实测出数(VERIFIED)命令 →
 ① 已有 Client 具名方法（typed/翻页/结构化模型）？ → 主入口=具名方法；**不**再进 products/pb_products；补 registry/测试/文档
 ② 已有同名产品位（products 或 pb_products 已登记该 cmd）？ → 复用；只补 registry/测试
 ③ 回包能被 session.parse 解析（ResultSets dict / TQL 信封 / 裸数组错误体）？ → products.json（get() 可达）
 ④ 否则（protobuf / bare JSON 对象 / ListHead+List / 管道文本 / base64 包裹）→ pb_products（call_pb 可达）
 ⑤ ErrorCode=0 骨架空（CHANNEL_OK）→ 不产品化，进 catalog/channel_ok.json
 ⑥ 服务端无响应/旧名（DEAD）→ dead_cmds.json
```
③④ 的判定必须在测试里钉住：`tests/test_v0_4_products.py`（products 条目）与 `tests/test_v0_4_pb.py`（pb 条目）各放一份"回包形状"静态断言（离线，用 registry 的 result 摘要与列数）。

**`products.json` 字段约定（P0-5）**：新增条目只允许四个键 `cmd / ctl / params / domain`；**带辅助 id 的条目**例外允许第 5 个键 `source`（对象，见 §9）。`_meta` 增两个键：`PRODUCTS=525`、`PB_PRODUCTS=50`，并重算 `_meta["域分类"]` 统计。

---

## 2. 分支合并与 catalog 设计

### 2.1 工作分支与提交序列（答复 PRD 待确认 Q2）

```
git switch -c refactor/v0.4-productization main          # 基线 e77ecae
git merge --no-ff unlock/unsolved-20261221 \
    -m "merge: 合入 unlock/unsolved-20261221（45 VERIFIED / 13 CHANNEL_OK / 3 DEAD 全部溯源留存）"
# 冲突只可能出现在 4 个 catalog 文件；按 §2.2 规则解；research/unlocked/ 是新增文件无冲突
# 之后：A 组各任务 -> B -> C -> D -> E -> F -> G，最后 PR 合回 main
```
- **必须用 merge（不是 cherry-pick）**：`research/unlocked/{README.md,registry.json,pb_request_builders.json,pb_request_builders.md}` 与 `unlock` 的提交历史是 45 条实测的**溯源证据**，`git log -- research/unlocked/registry.json` 要能查到"哪条什么时候用什么实验解的"。
- 合并提交后立刻 `git merge-base --is-ancestor unlock/unsolved-20261221 HEAD && echo OK`。
- `research/unlocked/` 进仓库正式目录（**不**挪到 `docs/`）：它是**机器可读事实源**（`registry.json` 是本批 45/13/3 的唯一口径），测试要读它（§8 T09）。

### 2.2 四个 catalog 文件的键级合并规则

统一规则（写进 `tools/merge_catalog.py`，**一次性脚本入仓**，后续再合分支可复用）：

```python
# 记录级合并（ctl_map）：
merged_rec = {**main_rec, **unlock_rec}          # unlock 覆盖同键；main 独有字段保留（实测：verified 1 条）
# 顶层合并（各文件）：
merged_doc = {**main_doc, **unlock_doc}          # unlock 覆盖同键值
# 元信息块不 union，整块取 unlock：{"说明", "约定", "未打通"}  ← "未打通"是状态快照，union 会把已打通的 key 又塞回来
# 落盘：json.dump(doc, ensure_ascii=False, indent=1)（沿用 main 的 indent=1；unlock 是 indent=2 → 这正是 14546 行 diff 的来源，一次规范化后消失）
```

| 文件 | 预期合并后 | 必须抽查（验收断言） |
|---|---|---|
| `tdxdata/_engine/catalog/ctl_map.json` | `commands` **802**、`verified` **546**、`probe_ok` **57**；`form` 分布 `{base:780, call:11, bare:10, pb_raw:1}`（QA 复核后 `dzjy_kzzxq` 按实测证据 `call→base`） | `commands["CWServ.ph_jjf10_ccxqy"]["ctl"]==23`；`commands["DataAggregation.queryBigDataEffect"]["ctl"]==36`；`commands["DataAggregation.queryRecommendedKeywords"]["ctl"]==42`；`commands["CWServ.ph_tdxdatacenter_tjcb_sy"]["ctl"]==33`；`commands["CWServ.ph_agf10_rdtc_bkztdb"]["form"]=="call"` 且 `params==["001","603028","","",0]`；`commands["HQServ.hq_nlp_db"]["form"]=="bare"`；`commands["HQServ.FXT"]["form"]=="bare"`；`commands["HQServ.SymbolFinder"]["form"]=="bare"`；`commands["HQServ.hq_nlp_app_peg"/"app_gxd"/"hq_nlp_abnormal_gold"]["form"]=="bare"`；`commands["HQServ.PBSample"]["form"]=="pb_raw"`；`set(main) ⊆ set(merged)` 且 `set(unlock) ⊆ set(merged)` |
| `dead_cmds.json` | **40** | 含 `CWServ.ph_tdxdatacenter_tfp`、`CWServ.ph_tdxdatacenter_cgfx`、`HQServ.hq_nlp_outer_live`；37 条原有条目逐字节不丢 |
| `form_measured.json` | **21** | +`CWServ.ph_agf10_rdtc_bkztdb: "call"`；原有 20 条值不变；`CWServ.tdx_vote: "bare"` 仍在 |
| `pb_specs.json` | 命令条目 **22**（21 + 补 `PBDeepWarn`） | `PBGPTips`/`PBSYSINFO` **补 `"kind": "pb"` + `ctl_verified`**（否则 `pb_api._load_specs()` 跳过 → `call_pb` 报"不在 pb_specs"）；`HQServ.PBDeepWarn` 由 `null` 补成 `{"kind":"pb","ctl":[19],"ctl_verified":19,"args":"Base64:CgIoABAAGP///////////wEgASgBMgBIAA==",…}` 并**从 `未打通` 删除** → 最终 `未打通 == {"PBZSTDDE2": …}` |
| `verified.json` / `revived_cmds.json` / `page_cmd_params.json` / `raw_args.json` | 不变（421 / 147 / 477 / 37） | 两分支逐字节相同，合并脚本只规范化格式或原样跳过 |

**格式与一致性守卫**：合并脚本末尾跑三项自检并 `raise`：① 键集合对账（上面表里两条 `⊆`）；② `records with ctl` 全为 int；③ `form ∈ {base, call, bare, obj, pb_raw}`。另外**合并后必须**把 `products.json` 里 `queryRecommendedKeywords` 的 `ctl` 从 41 改 **42**（否则 `tests/test_registry_consistency.py` 直接红）。

### 2.3 新增 `catalog/channel_ok.json`（13 CHANNEL_OK 的唯一事实源）

```json
{
  "说明": "通道通（ErrorCode=0、返回空骨架）但参数/数据未解 → **不是产品**；不得进 products.json / pb_products",
  "口径": {"来源": "research/unlocked/registry.json status=CHANNEL_OK", "更新": "2026-12-22"},
  "commands": {
    "CWServ.ph_zt_lhb_sy_ggxq_kzz": {"ctl": 30, "args": ["00501","","","1","600900"], "cols": 7, "note": "骨架 7 列 Content 空"},
    "...13 条...": {}
  }
}
```
- 13 条全部已存在于 `ctl_map`（`ctl` 可查）→ **不改 ctl_map 的 `verified` 布尔**（保持 546 口径），status 另走新函数。
- 与 `verified` 的冲突（7 条 `verified:true`）**不修**，只在 `ctlmap.status()` 里按 §2.4 优先级覆盖 —— 这正是 `stats()` docstring 早就写明的"口径不同别混"。

### 2.4 `ctlmap` 公开面增补（只增不减）

```python
# tdxdata/_engine/ctlmap.py
__all__ += ["channel_ok_for", "status"]            # 追加，不改动既有导出

_CHANNEL_OK_PATH = os.path.join(_CATALOG_DIR, "channel_ok.json")
_channel_ok_cache = None

def _channel_ok() -> dict:
    """懒加载边车（缺文件/坏文件返回 {} —— 与 `_verified()`/`_dead()` 同规矩）。"""

def channel_ok_for(cmd: str) -> dict | None:
    """命令 → CHANNEL_OK 记录（含 ctl/args/cols/note）；非该档返回 None。"""

def status(cmd: str) -> str | None:
    """**产品化口径**的唯一状态机（与 `tier_for()` 并存，不替换）：
       dead > channel_ok > verified > probe_ok > None
       verified 判据 = cmd in verified.json 或 ctl_map[cmd].verified 为真
    """
```
- `status()` 不写进 `stats()`（避免破坏既有 monkeypatch 测试的字段期望）；`stats()` 仅**追加**一个 `"channel_ok": len(_channel_ok())` 键（现有测试用 `==`，需同步改，列入 T05）。
- `form="pb_raw"` 的语义（新增取值，`ctlmap` 模块 docstring 与 `build_body` 同步）：
  > `pb_raw` = 请求体是**原样 protobuf 字节**，不属 `call()` 的 JSON 路径。`build_body(cmd)` 与 `session.body_of()` 遇 `pb_raw` **抛 `errors.ProtocolError`**，消息里直接指路 `call_pb()` / `get_intraday_samples()`；`form_for()` 仍返回 `"pb_raw"`（可查）。
  - `tests/test_ctlmap.py::test_stats_shape` 的 `set(s["forms"]) <= {"base","call","bare","obj"}` 改为 `<= {"base","call","bare","obj","pb_raw"}`（**允许集合扩一项，理由是实测证据**）。
- `tests/test_ctlmap.py:199` 的 `s["verified"] == 537` → **546**；`total == 800` → **802**；`dead == 37` → **40**；`counts.get(None) == 800-421-37-52` 这条派生断言改为按新基数重算（421/40/52 由合并后实测得）。

---

## 3. 45 条 VERIFIED 全量产品化映射表（核心交付）

**口径**：每条 VERIFIED **有且仅有一个主入口**（`get("name")` / `call_pb("name")` / 既有具名方法，三选一）；`call_pb` 对任意 `HQServ.*` 仍可兜底。列含义：
`形式`：P=`products.json`（get） / B=`pb_products`（call_pb） / M=既有具名方法 / R=已有产品（只补溯源）。`形态`：ctl_map 的 form（合并后值）。参数里的 `@code@`/`#date#`/`@jgid@` 是占位符（`_fill` 替换），其余**字面量原样保留**。

| # | 命令（registry 键） | ctl | 形态 | 形式 | 落地键名 | params 模板（`products.json`/`pb_products` 的 `params`） | 返回处理 | 域 |
|---:|---|---:|---|---|---|---|---|---|
| 1 | `HQServ.PBTipinfo` | 18 | base(PB) | M | `get_stock_tips` | — | protobuf → `sections/pb_channels._fetch_pb_table` | 行情 |
| 2 | `HQServ.PBPzxh` | 15 | base(PB) | M | `get_intraday_signals` | — | 同上 | 行情 |
| 3 | `HQServ.PBSYSINFO` | 18 | base | **B** | `pb_sysinfo` | `"Base64:CgUKA0dCSxICGgY5MjAwOTE="` | 16B protobuf → `decode_any` 返 pb tree | 行情 |
| 4 | `CWServ.tdx_vote` | 17 | **bare**(实测) | **P** | `tdx_vote` | `{"action":"vote_get","ids":["@code@"],"uid":"","type":1}` | ResultSets 1×5 → `Table` | 其他 |
| 5 | `CWServ.ph_agf10_rdtc_bkztdb` | 29 | **call** | **P** | `agf10_rdtc_bkztdb` | `["001","@code@","","",0]` | ResultSets 23×2（主题板块字典） | 板块与行业 |
| 6 | `CWServ.ph_tdxdatacenter_tdxrb_hk_rqb` | 38 | base | R | `hk_rqb`（已有） | 现值 `["001"]` | 表 100×10 | 龙虎榜与两融 |
| 7 | `CWServ.ph_tdxdatacenter_zttz_xqy` | 34 | base | R | `zttz_xqy`（已有） | 现值 `{"Params":["00301","880703","2"]}`（信封直通，**不动**） | 表 1×9 | 其他 |
| 8 | `CWServ.ph_tdxdatacenter_tjcb_sy` | 33 | base | **P** | `tjcb_sy` | `["00101","1"]` | ResultSets 20×8 | 其他 |
| 9 | `CWServ.ph_tdxdatacenter_dsjxy` | 31 | base | R | `dsjxy`（已有） | 现值 `["00101","3","","",0]`（timetype=3 与实测一致） | 3 表×14 列 | 其他 |
| 10 | `DataAggregation.queryKxdz` | 27 | bare | R | `queryKxdz`（已有） | 现值 `[{"queryType":"1","cycleTime":"0","currentPage":"1","pageSize":"4"}]` | 表 | 其他 |
| 11 | `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt` | 40 | base | **P** | `gzzc_ggxq_gzzt` | `["@code@","1"]` | ResultSets 1×5（N002=PE、N003=百分位、N004=档位、N005=说明） | 估值 |
| 12 | `DataAggregation.queryCardInfoContainPB` | 40 | bare | **P** | `queryCardInfoContainPB` | `[{"cardId":"HEAR_MESSAGE_CARD"}]` | 表 13.7KB（列名 R1/R2/R3，单元格是**JSON 文本**——文档写明需二次 `json.loads`） | 其他 |
| 13 | `HQServ.PBGPTips` | 17 | base | **B** | `pb_gptips` | `"Base64:CgUKA0dCSxICGgY5MjAwOTE="` | 80B protobuf（field4 嵌套公告结构含 YYYYMMDD 列） | 行情 |
| 14 | `HQServ.PBMoreGPData` | 21 | base(实为裸 proto) | **B** | `pb_moregpdata` | `"Base64:CgUKA0dCSxABGgY4ODEwMDYgBw=="`（= hex `0a050a0347424b10011a063838313030362007`） | 18.9KB **管道分隔文本**（`decode_any` → `("raw", bytes)` → 文档写明按 `|`/换行切） | 行情 |
| 15 | `phbkf10_cpbd`（= `CWServ.phbkf10_cpbd`） | 21 | base | **P**（新表） | `bkf10_cpbd` | `["00105","881001","1"]` | ResultSets 5×6（筹码变动榜） | F10与个股资料 |
| 16 | `CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzs` | 40 | base | **P** | `gzzc_ggxq_gzzs` | `["@code@","3Y","1"]` | 2 表，`parse` 只回**主表** 728×4（p3=1..4 → PE/PB/PS/PCF，文档写明；表2 需 `call_cmd` 原始调用） | 估值 |
| 17 | `DataAggregation.queryBigDataEffect` | 36 | bare | **P** | `queryBigDataEffect` | `[{"year":2025,"timetype":"3"}]` | TQL 信封 → `parse` PASS；**`year` 必须是 int**（字符串会失败）；换年份走 `call_cmd(params=...)`（`_fill` 会 stringify，**不要**给它造 `#year#` 占位符） | 其他 |
| 18 | `CWServ.ph_tdxdatacenter_cb_tjcb` | 33 | base | **P** | `cb_tjcb` | `["001","@code@",""]` | 6×4（报告期清单）；子表号 003 → 5×1 | 财报 |
| 19 | `CWServ.ph_tdxdatacenter_dzjy_kzzxq` | 36 | base（实测；旧标 call 仅 tap JS 单源） | **P** | `dzjy_kzzxq` | `["002","@code@","0",0,0]` | 8×N | 新股与再融资 |
| 20 | `CWServ.ph_agf10_gzfx` | 22 | base | **P** | `agf10_gzfx` | `["@code@","1Y","PE"]` | 242×2（N002 日期 / N008 PE 值）；p2∈{1Y,3Y}×p3∈{PE,PB} | F10与个股资料 |
| 21 | `CWServ.ph_zt_lhb_sy_yzxq` | 26 | base | **P** | `zt_lhb_sy_yzxq` | `["00402","","","",""]` | 1×3；**第 2 参必须空串**（传具体名 -1002） | 龙虎榜与两融 |
| 22 | `CWServ.ph_tdxdatacenter_tjcb_cwfx_cwbhqs` | 42 | base | **P** | `tjcb_cwfx_cwbhqs` | `["00101","@code@","#date#"]` | 1×N；**必须显式 `date=`**（用当天日期 → 空表） | 其他 |
| 23 | `CWServ.ph_tdxdatacenter_tjcb_zyyw` | 35 | base | **P** | `tjcb_zyyw` | `["00101","@code@","#date#"]` | 3×4 | 其他 |
| 24 | `HQServ.PBQQUnderly2` | 21 | base(PB) | M | `option_underlyings` | — | `hq_extra.parse_qq_underly` | 行情 |
| 25 | `CWServ.ph_agf10_slsqy` | 23 | base | **P** | `agf10_slsqy` | `["@code@"]` | 1×6（F10 风险提示） | F10与个股资料 |
| 26 | `HQServ.PBQQMonth` | 18 | base(PB) | M | `option_months` | — | `hq_extra.parse_qq_month` | 行情 |
| 27 | `HQServ.PBQQTXCode2` | 20 | base(PB) | M | `get_option_chain` | — | `hq_extra.parse_qq_chain` | 行情 |
| 28 | `HQServ.PBDeepWarn` | 19 | base(PB) | **B** | `pb_deepwarn` | `"Base64:CgIoABAAGP///////////wEgASgBMgBIAA=="` | 响应是 **base64(protobuf)** 993B（20 条预警，f2 嵌套 warnatom）→ `call_pb` 先落 raw，文档写明"先 `base64.b64decode` 再 `hd.decode_any`"；`pb_specs` 需补条目（见 §2.2） | 行情 |
| 29 | `HQServ.PBSample` | 17 | **pb_raw** | M | `get_intraday_samples` | — | `hq_pb` 分时 240 点 | 行情 |
| 30 | `HQServ.PBTickEx` | 17 | base(PB) | M | `get_ticks` | — | `hq_extra.ticks` | 行情 |
| 31 | `CWServ.ph_jjf10_cwxqy` | 23 | base | **P** | `jjf10_cwxqy` | `["zyzb","510050"]` | 115×11（**基金码字面量，绝不能写 `@code@`**） | 基金与ETF |
| 32 | `CWServ.ph_jjf10_ccxqy` | **23**（★26→23） | base | **P** | `jjf10_ccxqy` | `["zcpzb","510050","",0,0]` | 10×6 | 基金与ETF |
| 33 | `CWServ.ph_jjf10_bxxqy` | 23 | base | **P** | `jjf10_bxxqy` | `["lsjzb","510050",1]` | 20×5 | 基金与ETF |
| 34 | `CWServ.ph_jjf10_reits` | 23 | base | **P** | `jjf10_reits` | `["xmgs","508000"]` | 2×12（子模式 `xmgs`/`xmgk` 在文档标注，不拆两产品） | 基金与ETF |
| 35 | `CWServ.ph_jjf10_v2_cc` | 23 | base | **P** | `jjf10_v2_cc` | `["007","510050","",0,0]` | 6×1 | 基金与ETF |
| 36 | `CWServ.ph_jjf10_jjgszy` | 24 | base | **P** | `jjf10_jjgszy` | `["001","510050",0]` | 1×1（值是**辅助 id** `jjjl0000031`，文档写明供后续页） | 基金与ETF |
| 37 | `CWServ.ph_agf10_cw_zyzbxqy` | 28 | base | **P** | `agf10_cw_zyzbxqy` | `["@jgid@","",""]` | 5×1（Tdate）；**带 `source` 元数据**：`{"cmd":"CWServ.ph_agf10_zxts","ctl":22,"how":"c.get(\"zxts\", code=\"600519\") 第 3 列（如 gssh0600519）"}`；`@jgid@` 缺省为 `""` → 本地 `ParamError`（见 §4.3 错误语义） | 财报 |
| 38 | `HQServ.hq_nlp_db` | 18 | **bare** | **B** | `pb_hq_nlp_db` | `[{"ReqId":"2000","Code":"510050","FundType":"0","Index":"0","Num":"1000","Sort":"0","Desc":"0","modname":"module_valuation.dll"}]` | 2 结果集 JSON → dict；**base 形态回 `{}`**（文档标注必须 bare） | 行情 |
| 39 | `HQServ.FXT` | 12 | **bare** | **B** | `pb_fxt` | `{"Code":"600519","Setcode":1,"Period":0,"WantNum":20}` | `ListHead`+`List` JSON → dict（10 列/20 行）；base 形态 List 空 | 行情 |
| 40 | `HQServ.hq_nlp_abnormal_gold` | 29 | **bare** | **B** | `pb_hq_nlp_abnormal_gold` | `[{"ReqId":"2044","sortTpye":"38","sort":"1","page":"0","pageSize":"40","modname":"mod_abnormal_gold64.dll"}]` | 2 结果集（41×39）；**键名 `sortTpye` 是服务端拼写，不许"修正"** | 行情 |
| 41 | `HQServ.hq_nlp_app_peg` | 23 | **bare** | **B** | `pb_app_peg` | `[{"ReqId":"200316","safeScore":"60","Page":"0","PageSize":"20","SortType":"1","Desc":"1","modname":"mod_peg.dll"}]` | 11×10 | 行情 |
| 42 | `HQServ.hq_nlp_app_gxd` | 23 | **bare** | **B** | `pb_app_gxd` | `[{"ReqId":"2000","BeginDate":"2026-05-01","EndDate":"2026-12-21","Code":"600519","Market":1,"modname":"mod_gxd.dll"}]` | 1×33；键名大写（`Code/Market/BeginDate/EndDate`） | 行情 |
| 43 | `CWServ.ph_jjf10_xsjj` | 22 | base | **P** | `jjf10_xsjj` | `["510050"]` | 2 结果集 21×4 | 基金与ETF |
| 44 | `HQServ.SymbolFinder` | 21 | **bare** | **B** | `pb_symbolfinder` | `{"CodePrefix":"6005","Offset":0,"MaxCount":10,"HaveAB":1,"HaveQH":0,"HaveHK":0,"HaveUS":0,"HaveAllOther":0}` | `ListHead` 6 列 + `List` 10 行；base 形态 List 空 | 行情 |
| 45 | `DataAggregation.queryRecommendedKeywords` | **42**（main 41→42） | bare | R | `queryRecommendedKeywords`（已有） | 现值 `[]` | 表 76×3；**须把产品表里的 `ctl:41` 改 42** | 其他 |

**对账**：P=23 条 → `products` **502 + 23 = 525**；B=10 条 → `pb_products` **40 + 10 = 50**；M=7；R=5；M+R+P+B = 45 ✓。
新增具名方法 **0 个**（PRD P0-4 允许 ≤5，本批全部可由 `get()`/`call_pb()` 覆盖；`agf10_cw_zyzbxqy` 的 jgid 用 `source` 元数据 + 文档说明取值方式，**不在 `get()` 里隐式再发一次网络请求**）。→ `aio.py` 无需新增镜像方法（`test_aio_parity` 自然绿）。
新增 `domains.py` 规则 **3 条**（插在 `_RULES` 的 `("etf","基金与ETF")` 之前 / 相关族之前）：`("jjf10","基金与ETF")`、`("bkf10","F10与个股资料")`、`("tdx_vote","资讯与AI")`；其余 20 条按现有规则自动落域（已逐条核算，见上表"域"列）。
`_meta`：`PRODUCTS=525`、`PB_PRODUCTS=50`、`域分类` 重算（加 3 条规则后，23 条新增产品落域：基金与ETF **+7**、F10与个股资料 **+3**、财报 +2、估值 +2、其他 +5、资讯与AI +1、板块与行业 +1、龙虎榜与两融 +1、新股与再融资 +1，合计 23；10 条 `pb_products` 全落「行情」+10）。

**归并口径为何与 PRD 预估（~535）不同**（写进 PRD 验收修订，见 §10-1）：
PRD 的 535 是按「40 条缺口全部表格产品」估的；对账后 40 = 7（已有方法）+ 10（PB/bare 通道）+ 23（表格）。多出的 10 条 PB/bare 已通过 `pb_products` 全量产品化（`call_pb` 可达、可测试、可发现），只是不计入 `products` 计数。

---

## 4. 13 CHANNEL_OK / 3 DEAD 的落地方案

### 4.1 CHANNEL_OK（13）—— 只留痕，不产品化

| 处置点 | 具体做法 |
|---|---|
| 数据 | `tdxdata/_engine/catalog/channel_ok.json`（13 条：`ctl`/`args`/`cols`/`note`，含 `probe` 失败原因） |
| 状态 | `ctlmap.status(cmd) == "channel_ok"`；`ctlmap.channel_ok_for(cmd)` 返记录 |
| 调用语义 | `call_cmd(cmd)` 可查到 `ctl`（本来就在表里）→ 正常发请求；服务端 `ErrorCode=0` 但 Content 空 → `session.parse` 判 `EMPTY_RS` → `call()` 抛 `EmptyResult`（消息追加"通道通、当前参数/数据未解，不是命令不存在"的说明，走 `ctlmap.status()` 分支，**不改异常类**）；`allow_empty=True` 返回空 `Table` |
| 产品表 | **不进** `products.json` / `pb_products`（测试断言 `set(channel_ok) ∩ set(products_cmds|pb_cmds) == ∅`） |
| 文档 | README「已知限制」+ `docs/VERIFICATION.md`「附录：通道通但未出数（13 条）」表；`接口维护总册.md`「未登记清单」标注 |
| 发现 | `tdxdata cmds --status channel_ok`（CLI 新参数，T13）列出 13 条及原因 |

### 4.2 DEAD（3）—— 负证据入册

| 命令 | 替代指引（写进 `dead_cmds.json` 的 `note` 与 README） |
|---|---|
| `CWServ.ph_tdxdatacenter_tfp` | 旧名，已由 `tfp_v2_*` 家族（ctl 32/35–38，10 条已实现）替代 |
| `CWServ.ph_tdxdatacenter_cgfx` | 旧名，已由 `cgfx_*` 子命令（16 条）替代 |
| `HQServ.hq_nlp_outer_live` | 备用名，主名 `HQServ.hq_nlp_app_hundred_high`（ctl 32，已实现） |

- `dead_cmds.json` 37 → **40**；`ctlmap.tier_for(cmd) == "dead"`；`call()`/`call_cmd()`/`get()` 在**建连之前**抛 `NotSupportedError`（既有机制，无需新代码），消息里文案需带替代名（`dead_cmds.json` 加 `替代` 字段，`_check_dead_cmd` 拼进消息 —— 这是本批唯一要改 `client.py` 里 `_check_dead_cmd` 的地方，改动 ≤10 行）。
- 注意 `HQServ.hq_nlp_outer_live` 在 main 的 `ctl_map` 里是 `verified:true` → 合并后 unlock 值（无 verified）+ dead 档；`tier_for` 优先级 `dead > verified` 已落好，无需再判。

### 4.3 三类错误语义（P1-7，一条测试各一例）

| 场景 | 结果 | 落点 |
|---|---|---|
| CHANNEL_OK 空回包 | `EmptyResult`（消息含 "通道通/未解"）| `sections`/`call` 既有语义 + `status()` 分支 |
| DEAD 旧名 | `NotSupportedError`（消息含替代名） | `_check_dead_cmd` |
| `@jgid@` 未给（`get("agf10_cw_zyzbxqy")` 缺 `jgid=`） | `ParamError`（消息给出 `source.cmd` 与 `how`） | 新增在 `_check_empty_slots` 同族的前置校验：`_check_source_params(cmd, params)`（读 `products[name].source`；仅当值仍为空串时抛） | 

---

## 5. 性能设计（相对 0.3.0 可度量）

**原则**：先量化再动手；只做"不改语义"的改动；每项优化必须有 bench 前后数字，拿不到收益就回滚。**并发不放开**（`Client(concurrency=…)` 已删、`AsyncClient(max_concurrency=1)` 默认、`pacer.BASE_GAP=2.2` 全部不动）。

### 5.1 指标表（`tools/bench.py --save/--compare`）

| 指标 key | 测法（离线，不联网） | 0.3.0 基线取法 | v0.4 阈值 |
|---|---|---|---|
| `import_ms` | 5 次子进程 `import tdxdata` 墙钟中位数（`-X importtime` 附 profile） | 在 `git worktree add /tmp/base e77ecae` 里跑同一脚本 | ≤ **0.90×** |
| `parse_us` | 1000 次 `session.parse(<6KB ResultSets fixture>)` 均值 | 同上 | ≤ **0.85×** |
| `parse_union_us` | 1000 次 `session.parse(<5 个 ResultSet 的多表 fixture>)` | 同上 | ≤ **0.85×** |
| `get_cache_hit_us` | 200 次 `get("lhb")` 命中 `TTLCache`（monkeypatch 掉 `_ensure`，不发网络） | 同上 | 稳态 **≤ 1000 µs/次** |
| `build_body_us` | 1000 次 `ctlmap.fill` + `ctlmap.build_body("CWServ.ph_agf10_gsjj", 已 fill 参数)` | 同上 | ≤ 0.90× |
| `pb_decode_us` | 500 次 `pb.parse_table/PBSample 240 点 fixture` | 同上 | ≤ 0.90× |
| `mem_mb` | `tracemalloc` peak（200 次 cache-hit get 后 + `gc.collect()`） | 同上 | ≤ **1.20×** |

fixture：放 `tests/fixtures/perf/`（2 个 json/pb 字节串，总量 <100KB），bench 与测试共用，**不发网络**。

### 5.2 具体优化项（每条给出文件/函数，收益需 bench 复测）

1. **`session.parse()` 单趟化**（`tdxdata/_engine/session.py::parse`）：当前对每张 RS 计算 `_filled(rows)` 遍历全部单元格，随后又 `rows = [r for r in rows if _filled([r])]` 再遍历一遍；`union` 用 `if n not in union` 的 list 线性查重（列数大时 O(n²)）。改为：① 一次遍历同时累计 `filled`/行长/行数；② `union = list(dict.fromkeys(...))`（保序去重）。**返回值三元组结构不变**。
2. **读循环里别每包一次整段 `unwrap`**（`session._ask_locked`）：现在是 `if _complete(b"".join(dc.unwrap(b"".join(blobs))))` —— 每收到一个小包就全量解压+重扫。改为累积 `chunks`，仅当「新包末尾出现 `}` 或 `]`」或「累计字节跨 64KB」时做一次完整性判定；`keep_blobs=True` 路径（`ask_blobs`/`Transport`）行为必须逐字节不变（有 `tests/test_transport_arch001.py` 守）。
3. **`datacenter.unwrap()` 的增量友好**（`_engine/datacenter.py::unwrap`）：循环里 `HDR_RE.search(buf, pos)` 对大 buf 反复扫；在函数入口对 `len(buf) < 8` 快返，并把 `_try_zlib` 的候选偏移改成"命中后短路"的短路路径（现状已短路，仅加长度/魔数快路径）。收益以 bench 为准。
4. **避免重复 import 与重复建索引**：`client._templates()` 已是懒建；把 `_catalog()`/`_templates()` 的构建合并为**一次遍历**返回 `(products, pb_products, templates)`（`client/catalog.py`），少一次 502 循环。`import tdxdata` 时不做任何目录读取（现状已如此，**加测试守住**：`python -c "import tdxdata, os; assert not os.path.exists(...)"` 不现实 → 改为断言 `ctlmap._cache is None` 与 `client._CATALOG == {}`）。
5. **`__slots__` 只在新增内部类上用**（`_client/` 里的 mixin 不建对象、`_FetchSpec` 用 `@dataclass(slots=True)`——Python **3.10** 起支持，符合下限）。**不动** `models.py` 的公开 dataclass（`Table.domain` 这类运行期属性赋值是既有测试依赖，加 slots 会炸）。
6. **protobuf 热点局部绑定**（`_engine/pb.py`）：varint/`parse_table` 的循环把 `struct.unpack_from`、位运算常量绑到局部变量；把 `bytearray` 的 `extend` 改为预算长度的 `list.append` + `bytes()`（须 bench 验证）。
7. **缓存命中路径**：`call()` 命中缓存的路径上仍会构造 `timeliness.judge_unregistered(server_now=self._now())` —— `self._now()` 会走时钟对象；bench 显示它占 cache-hit 的主要成本时，改为在 `_stamp_table` 里**复用上次的判定结果**（同 `cmd`+`status_note` 且 `clock` 未推进时），否则不动。
8. **`import` 侧**：`tdxdata/__init__.py` 已把 `AsyncClient` 懒加载；`capabilities`（703 行）与 `_docgen` 在 import 期加载 —— 用 `-X importtime` 判定是否需改为 `__getattr__` 懒加载（**只在不破坏 `test_core.py::test_public_exports_complete` 与 gate 第 2/11 条的前提下**做；`getattr` 会触发 `__getattr__`，可行，但 `inspect.isclass` 判定在 `__all__` 循环里也会触发 import，收益须实测 >15% 的 import 时间才做）。

### 5.3 批量/并发（P1-2）

- 现状已有 `get_quotes(symbols, batch=100)`（`PBCombHQ` 批量，`MAX_BATCH`）、`get_samples(batch=15)`、`option_chain` 三步链缓存 —— **不新增线程/协程并发**（配额按来源 IP，实测结论已写进 `client.py` 文档头）。
- 新增文档化成本：`PBSample` 一只一次调用、`ph_jjf10_*` 每只一次、`PBDeepWarn` 一次可拿 20 条（`ItemNum` 调大）——写进 `docs/VERIFICATION.md` 的"调用成本"列。
- 守卫测试：`tests/test_no_concurrency.py` 必须继续绿（`Client(concurrency=…)` TypeError、`AsyncClient(max_concurrency=1)` 默认）。

---

## 6. 发布就绪（0.4.0）

| 项 | 现状 | v0.4 动作 |
|---|---|---|
| 版本 | `_version.py` = `0.3.0`（单源）+ docstring 里写"bump 到 0.3.0 ARCH-002" | 改 `__version__ = "0.4.0"`，docstring 更新 bump 理由（新增 45 条产品化 + 内部重构，**无破坏性变更**）；`__version_info__` 派生保持 |
| 依赖 | `dependencies = []` | 保持；`dev = ["pytest>=7"]` 不动 |
| 打包工具 | **无 `build` 模块**；有 setuptools 84.2.1 + wheel 0.48.0 | `python -m pip wheel . --no-deps --no-build-isolation -w dist`（等价 wheel 产出）；同时把 `python -m build` 写成**可选路径**（有就优先），写进 `docs/RELEASE.md`（P2-4） |
| 包内数据 | `package-data`: `py.typed`, `data/*.json`, `_engine/catalog/*.json` | `channel_ok.json` 落在 `_engine/catalog/` → **自动随包**，无需改 pyproject；`research/unlocked/*` **不进 wheel**（不在 `tdxdata` 包内，正确） |
| py.typed | 已存在 | 不动 |
| 门禁 | `tools/gate.py` 11 条；`EXPECT_PRODUCTS = 502`；第 3/10 条文案写死 502；第 5 条核 `tools/catalog/05-接口目录.md` | `EXPECT_PRODUCTS = 525`；第 3/10 条文案改数字；**第 4/5 条**：新 23 条产品 cmd 是否都在 `05-接口目录.md` 里？→ 新增的 2 条目录外命令（`queryCardInfoContainPB`、`gzzc_ggxq_gzzt`）与 unlock 新增的 11 条在 md 里**可能缺席** → 需在 `tools/catalog/05-接口目录.md` 追加对应行（T31 一并做），否则 gate 第 4 条会红 |
| CI | `.github/workflows/ci.yml`：3.10–3.14 × ubuntu/windows，`pytest -q -p no:cacheprovider -m "not online"` + `gate.py` + Build wheel | 不动流程；确认新增测试在 3.10 下不依赖 3.11+ 语法 |
| CHANGELOG | 顶部无 0.4.0 | 加 `## 0.4.0` 段（合并 + 45/13/3 + 525/50 + 802/546/40 + 重构 + 性能数字） |
| README | 徽章/正文/表写 502 / 40 / 800 / 37 / 542 | 全部改 525 / 50 / 802 / 40 / 575；`<!-- BEGIN: ... -->` 生成块由 `_docgen`/`tests/test_readme_drift.py` 逐字比对 → **只能改生成函数的输入（数据），不能手改块内文字**；A16 索引 502 → 525 由生成函数产出；README 保持 **CRLF**（`test_readme_keeps_crlf_line_endings` 守） |
| `接口维护总册.md` | 写 542 条已注册（502+40）、待登记 13+73 | 更新为 575（525+50）、新增 §「unlock 分支成果（45 VERIFIED / 13 CHANNEL_OK / 3 DEAD）」+ 未登记清单收敛 |
| `docs/ERROR-CODES.md` | — | 追加 CHANNEL_OK / DEAD 替代名 / jgid 缺失三条 |
| `docs/VERIFICATION.md` | — | 追加 45 条实测证据摘要（来自 registry，可追溯）+ 调用成本列 |
| 新文档 | — | `docs/productization-mapping-v0.4.md`（本文 §3 的落盘版，作为口径基线）、`docs/RELEASE.md`（P2-4：构建/安装/发布清单） |

**安装验证脚本（`tools/verify_release.py`，纯标准库，可离线）**：建临时 venv → `pip install --no-deps dist/tdxdata-0.4.0-py3-none-any.whl` → 子进程断言 `tdxdata.__version__ == "0.4.0" == importlib.metadata.version("tdxdata")`、`importlib.metadata.requires("tdxdata")` 为空、`tdxdata --help` 退出码 0、`Client(clock_probe=False).products()` 长度 525、`tl = client.ctlmap.status("HQServ.hq_nlp_db") == "verified"`。

---

# Part B 任务分解

## 7. 依赖包

**新增第三方依赖：无（红线：`dependencies = []`）**。开发期只用到测试已声明的 `pytest>=7`。
离线测试命令（**必须带 `-p no:pylama`**，沙箱里 `pylama` 插件缺 `pkg_resources` 会 import 报错）：
```
python3 -m pytest tests -q -p no:pylama -m "not online"
```
工具链（已核实可用）：`setuptools 84.2.1` / `wheel 0.48.0` / `python3 -m pip wheel` / `python3 tools/gate.py`（无 `build` 模块 → 用 pip wheel 或先 `pip install build`）。

## 8. 任务列表（有序、标依赖、标文件、标验收）

约定：**复杂度** = S（<1h，机械）/ M（1–3h，需读代码）/ L（>3h，需设计与试错）。文件路径全部相对仓库根。

### 阶段 A —— 合并与 catalog（5 个任务）

| ID | 目标 | 涉及文件 | 依赖 | 验收命令/判据 | 复杂度 |
|---|---|---|---|---|---|
| **T01** | 开分支 + `--no-ff` 合入 unlock；`research/unlocked/*` 入仓；解 4 个 catalog 冲突（按 §2.2） | `research/unlocked/{README.md,registry.json,pb_request_builders.json,pb_request_builders.md}`、`tdxdata/_engine/catalog/{ctl_map,dead_cmds,form_measured,pb_specs}.json` | — | `git merge-base --is-ancestor unlock/unsolved-20261221 HEAD`；`ls research/unlocked` 4 文件；`python3 -c "import json;d=json.load(open('tdxdata/_engine/catalog/ctl_map.json'));assert len(d['commands'])==802"` | M |
| **T02** | 写 `tools/merge_catalog.py`（记录级 union、unlock 覆盖、元信息块整块取 unlock、indent=1 规范化、键集合自检）并重跑落盘 | `tools/merge_catalog.py`、4 个 catalog json | T01 | `python3 tools/merge_catalog.py --check` 退出码 0；断言 `verified==546`、`dead==40`、`form_measured==21`、`main⊆merged`、`unlock⊆merged`；抽查 §2.2 表里 11 条 | M |
| **T03** | absorb 勘误：`pb_specs` 补 `kind`/`ctl_verified`（PBGPTips/PBSYSINFO/PBDeepWarn）、`未打通` 只剩 PBZSTDDE2；`products.json` 的 `queryRecommendedKeywords.ctl→42`；`ctl_map` 里 `HQServ.PBSample.form=pb_raw` 加 `note` | `pb_specs.json`、`data/products.json`、`ctl_map.json` | T02 | `pb_api.PB` 含 `HQServ.PBGPTips/PBSYSINFO/PBDeepWarn`（`python3 -c "from tdxdata._engine import pb_api;print(sorted(k for k in pb_api.PB if 'PB' in k))"`）；`python3 -m pytest tests/test_registry_consistency.py -q -p no:pylama` 绿 | M |
| **T04** | 新增 `channel_ok.json`（13 条）+ `ctlmap.channel_ok_for/status` + 文档串；`stats()` 追加 `channel_ok` 键；`pb_raw` 语义（`build_body`/`form_for` 文档） | `tdxdata/_engine/catalog/channel_ok.json`（新）、`tdxdata/_engine/ctlmap.py`、`tests/test_ctlmap.py`（允许 form 集 +1） | T02 | `python3 -c "from tdxdata._engine import ctlmap as c;assert c.status('CWServ.ph_zt_lhb_sy_ggxq_kzz')=='channel_ok';assert c.status('HQServ.hq_nlp_outer_live')=='dead';assert c.status('HQServ.hq_nlp_db')=='verified';assert c.stats()['channel_ok']==13"` | M |
| **T05** | 跟随更新"计数钉死"的既有测试与门禁常量（清单见 §9.4） | `tests/test_ctlmap.py`、`tests/test_dead_cmds.py`、`tests/test_registry_consistency.py`、`tests/test_cli.py`、`tests/test_core.py`、`tests/test_catalog_cache.py`、`tests/test_packaging.py`、`tests/test_param_slots.py`、`tools/gate.py`（`EXPECT_PRODUCTS`） | T04 | `python3 -m pytest tests -q -p no:pylama -m "not online"`（除 B 组待改项外全绿） | M |

### 阶段 B —— 数据层产品化（5 个任务）

| ID | 目标 | 涉及文件 | 依赖 | 验收命令/判据 | 复杂度 |
|---|---|---|---|---|---|
| **T06** | `products.json` 新增 23 条（§3 表 P 行，键名/params/ctl/domain 逐字照抄）；`_meta` 更新（PRODUCTS=525、域统计重算）；`domains.py` 加 3 条规则 | `tdxdata/data/products.json`、`tdxdata/domains.py` | T05 | 断言 `len(products)==525`、23 个键都在、`_meta["PRODUCTS"]==525`、`domain_of()` 聚合 == `_meta["域分类"]`；`python3 -m pytest tests/test_registry_consistency.py tests/test_param_slots.py tests/test_mapping_products.py -q -p no:pylama` 绿 | L |
| **T07** | `pb_products` 新增 10 条（§3 表 B 行；protobuf 用 `Base64:...` 字符串、bare 用 list/dict 字面量；`domain` 必填） | `tdxdata/data/products.json` | T06 | 断言 `len(pb_products)==50`、10 个键都在、无 `products`/`pb_products` 键名或 cmd 冲突（除既有 2 条 products 内部重复） | M |
| **T08** | 落盘映射表与证据：`docs/productization-mapping-v0.4.md`（§3 表 + 判定树 + 对账）、`docs/VERIFICATION.md` 追加 45 条证据摘要、`docs/ERROR-CODES.md` 追加 3 类错误语义 | `docs/productization-mapping-v0.4.md`（新）、`docs/VERIFICATION.md`、`docs/ERROR-CODES.md` | T07 | 文档内 45 行齐全（`grep -c '^| ' ` ≥ 45）；`docs/` 内无 3.11+ 语法描述，链接可读 | M |
| **T09** | `tests/test_unlock_registry.py`：45/13/3 对账；每条 VERIFIED **恰好一个**主入口（products ∪ pb_products ∪ 既有方法集）；可追溯到 registry 的 cmd+ctl；CHANNEL_OK/DEAD 不在产品表 | `tests/test_unlock_registry.py`（新） | T07 | `python3 -m pytest tests/test_unlock_registry.py -q -p no:pylama` 绿；故意删一条产品会红（自测） | M |
| **T10** | `tests/test_v0_4_products.py` / `tests/test_v0_4_pb.py`：新条目的结构断言（字段集白名单、占位符规则、ctl 与 ctlmap 一致、bare 形态标注、`params` 里不出现把基金码/板块码写成 `@code@`） | 两个新测试文件 | T07 | 两个文件绿；`test_placeholder_guard.py` 绿（新 params 无未登记占位符） | M |

### 阶段 C —— 代码层 API（5 个任务）

| ID | 目标 | 涉及文件 | 依赖 | 验收命令/判据 | 复杂度 |
|---|---|---|---|---|---|
| **T11** | `pb_raw` 走通：`ctlmap.build_body` 与 `session.body_of` 遇 `pb_raw` 抛 `ProtocolError` 并指路 `call_pb`/`get_intraday_samples`；`form_for` 仍可查 | `tdxdata/_engine/ctlmap.py`、`tdxdata/_engine/session.py`、`tests/test_form_consistency.py` | T04 | 新增用例 2 条（build_body/body_of 各一）；`python3 -m pytest tests/test_form_consistency.py tests/test_ctlmap.py -q -p no:pylama` 绿 | M |
| **T12** | `channel_ok` 语义：`call()`/`call_cmd()` 在 `EMPTY`/`EMPTY_RS` 分支对 `status=="channel_ok"` 追加说明文案（**异常类不变**）；`_check_dead_cmd` 拼替代名（读 `dead_cmds.json` 新字段 `替代`） | `tdxdata/client.py`（或拆分后的 `_client/guard.py`+`_client/dc_api.py`，顺序按 T16 之后则落在新文件）、`dead_cmds.json`（加 `替代` 字段） | T04 | `tests/test_dead_cmds.py` 绿 + 新用例：3 条 DEAD 的 `NotSupportedError` 消息含替代名；channel_ok 的 `EmptyResult` 消息含 "通道通" | M |
| **T13** | 可发现性：CLI `tdxdata cmds --status {verified,channel_ok,dead,probe_ok,all}`、`tdxdata products --status`；`capabilities` 文案补新能力说明（若 `CAPABILITIES` 有对应行）；`domains` 统计随 T06 | `tdxdata/cli.py`、`tdxdata/capabilities.py`、`tests/test_cli.py` | T04 | `python3 -m tdxdata cmds --status channel_ok --limit 50` 输出 13 条；`python3 -m pytest tests/test_cli.py -q -p no:pylama` 绿 | M |
| **T14** | 参数与辅助 id 规则：`_check_source_params()`（`get()` 时 `@jgid@` 仍为空 → `ParamError` 带 `source.how`）；`_check_empty_slots` 覆盖新模板（vf: `["001","","","",""]` 合法不误杀）；`products.json` 的 `source` 字段读取路径 | `tdxdata/_client/guard.py`（或临时在 `client.py`）、`tests/test_param_slots.py` | T06 | 用例：`get("agf10_cw_zyzbxqy")`（不传 jgid）→ `ParamError` 且消息含 `ph_agf10_zxts`；`get("agf10_cw_zyzbxqy", jgid="gssh0600519")` 不发请求前不报错（stub session） | M |
| **T15** | 离线契约测试：`tests/test_channel_ok.py`（13 条在目录可查 ctl、`status()`、`call_cmd` 走 stub 返 EMPTY_RS → EmptyResult、不在产品表） | `tests/test_channel_ok.py`（新） | T12 | 该文件绿；`python3 -m pytest tests -q -p no:pylama -m "not online"`（A/B/C 合计全绿） | M |

### 阶段 D —— 重构（拆 `client.py`，7 个任务）

| ID | 目标 | 涉及文件 | 依赖 | 验收命令/判据 | 复杂度 |
|---|---|---|---|---|---|
| **T16** | 建 `_client/` 包；**第一批搬迁：纯模块级函数**（helpers + 常量），`client.py` 保留同名再导出；不改行为 | `tdxdata/_client/__init__.py`（新）、`tdxdata/_client/helpers.py`（新）、`tdxdata/client.py` | T15 | 全量离线测试绿（`-p no:pylama`）；`python3 -c "from tdxdata.client import _fill,_hhmm,_quote_from_row,_INTRADAY"` 通过 | M |
| **T17** | 搬 `catalog.py` + `guard.py`（`_catalog/_templates/_load_products/_filter_products/products/pb_products/domains` + `_cmd_params/_check_dead_cmd/_check_empty_slots/_near_cmd_hint/_catalog_total/_check_cmd_prefix/_pace/_note_limited`），并入 mixin `_CatalogMixin`/`_GuardMixin` | `_client/catalog.py`、`_client/guard.py`、`client.py`（继承列表） | T16 | 全量测试绿；`python3 -c "import tdxdata;print(len(tdxdata.Client().products()))"` == 525 | M |
| **T18** | 搬 `state.py` + `pipeline.py`（session/clock/provenance/`_fetch`/`_stamp_table`/`_finish_*`/`_make_table`） | `_client/state.py`、`_client/pipeline.py` | T17 | 全量测试绿；重点跑 `tests/test_provenance.py tests/test_timeliness.py tests/test_meta_coverage.py tests/test_table_contract.py` | L |
| **T19** | 搬 `dc_api.py`（`call/call_cmd/call_pb/get/_get_with_params/_describe_product`） | `_client/dc_api.py` | T18 | 全量测试绿；重点 `tests/test_call_cmd.py tests/test_get_mapped.py tests/test_dead_cmds.py tests/test_bare_error.py tests/test_tql_envelope.py` | L |
| **T20** | 搬行情与 sections 委托（`market_kline.py`/`market_quotes.py`/`sections_api.py`） | 3 个新文件 | T19 | 全量测试绿；重点 `tests/test_symbol_scope.py tests/test_quote_assets.py tests/test_option_chain.py tests/test_pb_sample.py tests/test_tick_fields.py` | L |
| **T21** | 门面收敛：`client.py` 只剩 `Client`（继承 + `__init__` + 生命周期 + 诊断 + 再导出）；新增 `tests/test_client_split.py`（`client.py` 行数 ≤ 2000（实际应 ≤ 520）、公开导入路径、`client` 模块私有名再导出清单、`Client.__module__`、`dir(Client)` 公开名 == 重构前快照） | `client.py`、`tests/test_client_split.py`（新） | T20 | `wc -l tdxdata/client.py` ≤ 520；新测试绿；`python3 -m pytest tests -q -p no:pylama -m "not online"` 绿 | M |
| **T22** | 依赖体检与门禁复核：循环导入静态检查（`python3 tools/check_imports.py`（新，纯 ast 扫 `_client/*` 是否 import `client.py`，mixin 之间不得互相 import））；`python3 tools/gate.py`（第 11 条 docstring：新 mixin 方法必须带 docstring） | `tools/check_imports.py`（新）、`_client/*.py` 的 docstring | T21 | `python3 tools/check_imports.py` 0 违规；`python3 tools/gate.py` 全绿（不含 online） | S |

### 阶段 E —— 性能（5 个任务）

| ID | 目标 | 涉及文件 | 依赖 | 验收命令/判据 | 复杂度 |
|---|---|---|---|---|---|
| **T23** | 写 `tools/bench.py`（§5.1 指标；`--save FILE` / `--compare FILE` / `--only KEY`；stdout 出 JSON + 表格）+ fixtures；在 `git worktree add /tmp/tdx_030 e77ecae` 里采 0.3.0 基线存 `tools/bench_baseline_0.3.0.json` | `tools/bench.py`（新）、`tests/fixtures/perf/*`（新）、`tools/bench_baseline_0.3.0.json`（新） | T05 | `python3 tools/bench.py --only import_ms,parse_us` 输出可解析 JSON；`--compare tools/bench_baseline_0.3.0.json` 退出码 0（阈值由 `--strict` 控制） | M |
| **T24** | 优化 1：`session.parse()` 单趟 + `dict.fromkeys` union；`_ask_locked` 增量完整性判定（`ask`/`ask_blobs` 契约不变） | `tdxdata/_engine/session.py` | T23 | `bench --compare` 的 `parse_us`/`parse_union_us` ≤0.85×；`python3 -m pytest tests/test_session_offline_b4.py tests/test_transport_arch001.py tests/test_tql_envelope.py -q -p no:pylama` 绿 | L |
| **T25** | 优化 2：`_catalog()`/`_templates()` 合并为一次遍历；`unwrap` 快路径；缓存命中路径 `_now()` 复用（仅在 bench 显示占比 >10% 时做） | `_client/catalog.py`、`_engine/datacenter.py`、`_client/pipeline.py` | T24 | `get_cache_hit_us` ≤1000µs；`import_ms` ≤0.90×（或给出 `-X importtime` 证据说明为何 no-op）；全量测试绿 | M |
| **T26** | 优化 3：`pb.py` 热点局部绑定；`_FetchSpec` 用 `@dataclass(slots=True)`；记录 `-X importtime` 结论与 `slots` 决定进 `docs/PERF.md` | `_engine/pb.py`、`_client/pipeline.py`、`docs/PERF.md`（新） | T25 | `pb_decode_us` ≤0.90×；`mem_mb` ≤1.20×；全量测试绿 | M |
| **T27** | 性能回归门禁：`tests/test_bench_smoke.py`（bench 可跑、指标键齐全、阈值断言用宽松上界防 CI 抖动，如 `parse_us` ≤ 1.05×基线）；`docs/PERF.md` 写指标表与差值 | `tests/test_bench_smoke.py`（新）、`docs/PERF.md` | T26 | 新测试绿；`python3 -m pytest tests -q -p no:pylama -m "not online"` 绿 | S |

### 阶段 F —— 文档与发布（5 个任务）

| ID | 目标 | 涉及文件 | 依赖 | 验收命令/判据 | 复杂度 |
|---|---|---|---|---|---|
| **T28** | 版本 bump 到 0.4.0；`CHANGELOG.md` 加 0.4.0 段（合并/45-13-3/525-50/802-546-40/重构/性能数字）；`_version.py` docstring 更新 | `tdxdata/_version.py`、`CHANGELOG.md` | T21 | `python3 -c "import tdxdata;assert tdxdata.__version__=='0.4.0'"`；`python3 -m pytest tests/test_version.py tests/test_deprecation.py -q -p no:pylama` 绿 | S |
| **T29** | README 同步：徽章/正文数字 502→525、40→50、800→802、37→40；生成块（`_docgen` 输入变了自动跟着变）与 A16 索引重建；**保持 CRLF** | `README.md`、`tdxdata/_docgen.py`（若生成函数里写死数字则改其数据源） | T28 | `python3 -m pytest tests/test_readme_drift.py -q -p no:pylama` 绿；`file README.md` 仍 CRLF | M |
| **T30** | `接口维护总册.md` 更新（542→575 总表、PB 详解补 3 条、未登记清单收敛、新增 unlock 成果节）；`docs/RELEASE.md`（P2-4：构建/安装/PyPI 清单）；`docs/productization-mapping-v0.4.md` 定稿 | `接口维护总册.md`、`docs/RELEASE.md`（新）、`docs/productization-mapping-v0.4.md` | T29 | 总册内数字与 products.json 一致（脚本 `tools/verify_v0_4.py` 断言） | M |
| **T31** | `tools/catalog/05-接口目录.md` 补齐新 23 条产品与 unlock 新增命令的 ctl 行；`tools/gate.py` 第 3/4/5/10 条文案与 `EXPECT_PRODUCTS` 更新 | `tools/catalog/05-接口目录.md`、`tools/gate.py` | T06 | `python3 tools/gate.py`（不含 online）全绿，第 3 条显示 525、第 4 条 "可核对 == 窗口" | M |
| **T32** | `tools/verify_release.py` + 实际构建：`python3 -m pip wheel . --no-deps --no-build-isolation -w dist`，临时 venv 安装验证（版本/Requires 空/CLI/525/py.typed 在包内） | `tools/verify_release.py`（新）、`dist/`（产物不入仓） | T30 | `python3 tools/verify_release.py` 输出全 PASS；`python3 -m pip show` 字段检查 | M |

### 阶段 G —— 测试与收口（4 个任务）

| ID | 目标 | 涉及文件 | 依赖 | 验收命令/判据 | 复杂度 |
|---|---|---|---|---|---|
| **T33** | 计数防漂移（P1-8）：`tests/test_readme_counts.py` 断言 README 徽章/正文数字 == `products.json` 实际（525/50）+ `ctlmap.stats()`（802/546/40/13）；`tools/verify_v0_4.py` 做 45/13/3 + 对账表核对 | `tests/test_readme_counts.py`（新）、`tools/verify_v0_4.py`（新） | T30 | 两个脚本/测试通过；手动改 README 一个数字会红 | M |
| **T34** | API 兼容快照（P0-9）：`tests/test_compat_0_3.py` 记录 0.3.0 的 `tdxdata.__all__` 集合、`Client` 公开成员名 + `inspect.signature` 字符串、`errors` 继承关系、`Table/Bar/Series` 字段名；断言 `0.3.0 ⊆ 0.4.0` 且签名/字段不变；`_deprecation.DEPRECATED_API/MIGRATIONS` 与实际一致 | `tests/test_compat_0_3.py`（新）、`tdxdata/_deprecation.py`（如有新增登记） | T21 | 新测试绿；`python3 -m pytest tests/test_deprecation.py tests/test_core.py -q -p no:pylama` 绿 | M |
| **T35** | 错误语义三类离线用例（P1-7）+ 参数出处用例（P0-5）：每类 1 条（channel_ok 空 / dead 旧名 / jgid 缺）+ 新 23 条产品 params 的"逐位出处"注释与断言（不含把基金码/板块码写成 `@code@`） | `tests/test_error_semantics_v0_4.py`（新，或并入 `tests/test_channel_ok.py`） | T15 | 新测试绿 | S |
| **T36** | 收口：跑 `python3 -m pytest tests -q -p no:pylama -m "not online"` + `python3 tools/gate.py` + `python3 tools/bench.py --compare tools/bench_baseline_0.3.0.json --strict` + `python3 tools/verify_v0_4.py`；写 `docs/arch-productization-v0.4.md` 的「实施结果」附录（实际行数/指标/条数）；开 PR 合回 `main` | 全部；`docs/arch-productization-v0.4.md`（附录） | T32,T33,T34,T35 | 四条命令全绿；`wc -l tdxdata/client.py` ≤ 520；`python3 -c "import tdxdata"` 成功 | M |

**任务统计**：总 **36** 个；阶段分布 A=5 / B=5 / C=5 / D=7 / E=5 / F=5 / G=4（各组 ≤10 ✓）。

### 8.x 任务依赖图

```mermaid
graph TD
  T01 --> T02 --> T03 --> T04 --> T05
  T05 --> T06 --> T07 --> T08 --> T09
  T07 --> T10
  T04 --> T11 --> T15
  T04 --> T12 --> T15
  T04 --> T13
  T06 --> T14
  T15 --> T16 --> T17 --> T18 --> T19 --> T20 --> T21 --> T22
  T05 --> T23 --> T24 --> T25 --> T26 --> T27
  T21 --> T28 --> T29 --> T30 --> T32
  T06 --> T31
  T30 --> T33
  T21 --> T34
  T15 --> T35
  T32 --> T36
  T33 --> T36
  T34 --> T36
  T35 --> T36
```

> **顺序提醒**：E 组（性能）依赖 T05 的计数更新（bench 不读产品条数，但 baseline 采集要在 catalog 合并前用 `main` 的 worktree）；T12/T14 若在 T16–T21 后做会搬一次文件 —— 因此把 A/B/C 排在 D 之前，**D 组搬迁的代码包含 C 组新增的 `_check_source_params`**。

---

## 9. 共享知识（跨文件约定）

### 9.1 命名 / 改名约定
- 新 `products` 键 = 命令短名去掉 `ph_` / `ph_tdxdatacenter_` / `tdxdatacenter_` 前缀（沿用 unlock 落地的可读族名，见 §3 表；`jjf10_*`/`agf10_*`/`gzzc_ggxq_*`/`tjcb_*` 为族名）。
- 新 `pb_products` 键 = `pb_` + 命令短名（去掉 `HQServ.`，全小写），如 `pb_sysinfo`、`pb_hq_nlp_db`、`pb_app_peg`、`pb_symbolfinder`；与既有 `pb_*` 键冲突时加族后缀。
- 新 `channel_ok.json`/`dead_cmds.json`/`ctl_map.json` 的键**必须是完整命令名**（`CWServ.ph_*` / `HQServ.*`，**冒号仅出现在既有 `HQServ:PBTipinfo` 这类历史写法里，新键一律用点号**；`HQServ:PBTipinfo` 的 registry 键需在 registry 内保留原样以保溯源，产品侧用 `HQServ.PBTipinfo`）。
- 具名方法 / 公开符号改名禁止：需要改走 `_deprecation.py::DEPRECATED_API` + `MIGRATIONS` 登记（`tests/test_deprecation.py` 守）。

### 9.2 `products.json` / `pb_products` 字段约定
```jsonc
// products 条目（只允许这 5 个键；source 仅"带辅助 id"的条目可有）
{
  "cmd": "CWServ.ph_agf10_cw_zyzbxqy",   // 必填，点号形态，必须存在于 ctl_map.json
  "ctl": 28,                             // 必填 int，必须 == ctl_map[cmd].ctl（test_registry_consistency 守）
  "params": ["@jgid@", "", ""],          // 必填；list|dict；占位符只允许 ctlmap.PLACEHOLDER ∪ DATE_PLACEHOLDER ∪ {{searchText}}
  "domain": "财报",                       // 必填；必须 == domains.domain_of(cmd)
  "source": {                            // 可选；仅当 params 含"内部 id"（@jgid@/@qsid@ 等）时
    "cmd": "CWServ.ph_agf10_zxts",       //   取值来源命令（必须在 ctl_map 里）
    "ctl": 22,
    "how": "c.get(\"zxts\", code=\"600519\") 第 3 列（如 gssh0600519）",
    "missing": "ParamError"              //   未提供时的语义
  }
}
```
- 占位符铁律：`@code@` **只给 6 位证券代码**；基金代码（`510050`）、板块码（`881001`/`880703`）、子模式码（`00101`/`zcpzb`/`xmgs`）、分页位、期货合约（`IF2611`）、内部 id（`gssh…`/`jjjl…`）**必须字面量**（或 `@jgid@` 这类专用占位符）；`0`（int）与 `"0"`（str）**不能互换**（`ph_agf10_zxts5` 的 p3 必须是 int）。
- `_meta` 必须与文件实际一致：`PRODUCTS` = `len(products)`、`PB_PRODUCTS` = `len(pb_products)`、`域分类` = 由 `domain_of` 现算。
- `pb_products` 条目同样 4 键（`cmd/ctl/params/domain`）；protobuf 类 `params` 写 `"Base64:…"` 字符串；bare JSON 类写 list/dict 字面量。

### 9.3 测试文件命名与形态
- 新增测试一律 `tests/test_<主题>.py`；对 v0.4 的测试用 `test_v0_4_*.py` / `test_channel_ok.py` / `test_unlock_registry.py` / `test_client_split.py` / `test_compat_0_3.py` / `test_readme_counts.py` / `test_bench_smoke.py`。
- **红线（gate 第 7 条）**：`test_*.py` 里**不得出现 `Client(` / `Session(` / `AsyncClient(` 字面量**（离线约束，用 `getattr(tdxdata, "Client")` 或 `Client.__new__` + stub）。
- 全部离线，`pytest.mark.online` 才允许真实网络；跑法固定 `python3 -m pytest tests -q -p no:pylama -m "not online"`。
- 计数型断言必须写"期望值 + 出处"（如 `assert len(products) == 525, "见 docs/productization-mapping-v0.4.md §对账"`）。

### 9.4 既有"钉数字"位置清单（改数必须同步，别只改一处）
| 文件 | 位置 | 现值 → 新值 |
|---|---|---|
| `tests/test_core.py` | `len(pj["products"])`、`len(pj["pb_products"])`、`len(c.products())` | 502→525、40→50 |
| `tests/test_cli.py` | `payload["products"]`、`payload["pb_products"]`、`ctl_map.total`、`tiers.dead`、`"502" in text` | 502→525、40→50、800→802、37→40、"502"→"525" |
| `tests/test_catalog_cache.py` | `len(...)==502`、`==40` | 525 / 50 |
| `tests/test_ctlmap.py` | `s["total"]==800`、`s["verified"]==537`、`s["dead"]==37`、`s["verified_rows"]==421`、tier 计数 `800-421-37-52`、`len(verified)==421`、`len(dead)==37`、`set(forms)<= {4 项}`、`len(form_measured)==20` | 802 / 546 / 40 / 421 / 重算 / 421 / 40 / `+pb_raw` / 21 |
| `tests/test_packaging.py` | 安装后 `products` 数 | 525 |
| `tests/test_registry_consistency.py` | `_BASE_*` 下界 | 上调（419→440 等，只当下界） |
| `tests/test_readme_drift.py` | 无硬编码（逐字比生成函数） | 无需改，但 README 数字须来自生成函数 |
| `tools/gate.py` | `EXPECT_PRODUCTS = 502`、第 3/10 条判据文案 | 525 + 文案 |

### 9.5 红线清单（不可违反）
1. **零第三方依赖**：`pyproject.toml` 的 `dependencies = []` 不变；运行时只 import 标准库；`dev` 组只有 `pytest`。
2. **Python 3.10 语法上限**：不用 `typing.Self`(3.11)、`ExceptionGroup`/`except*`(3.11)、`tomllib`(3.11)、`asyncio.TaskGroup`(3.11)、`match`（可用，3.10 起）、`X | Y` 类型语法（可用，3.10 起）。`dataclass(slots=True)` 可用（3.10 起）。
3. **公开 API 兼容**：`tdxdata.__all__` 只增不减（**当前 54 个符号**，逐项 `getattr` 可达）；`Client` 现有公开方法名/签名/返回模型不变（**当前 `dir(Client)` 非 `_` 开头 51 个**，`unique_entry` 一律以 `Client` 上的解析结果为准）；异常层次（`TdxError` 派生）不变；`ctlmap` 既有导出不变。任一新增需在 `tests/test_compat_0_3.py` 里留证据（快照 `sorted(tdxdata.__all__)` 与 `sorted(dir(Client) 非下划线)`）。
4. **`AsyncClient` 方法集 == `Client` 公开名**（`tests/test_aio_parity.py`）：本批**不加公开方法**；若将来加，必须同时给 `aio.py` 加镜像（或进 `SELF_ONLY` 封闭集，需评审）。
5. **不得放开并发**：`Client(concurrency=…)` 必须仍抛 `TypeError`；`AsyncClient(max_concurrency=1)` 默认；`pacer.BASE_GAP=2.2` 不动。
6. **不造假数据**：无数据/通道不通用既有异常（`EmptyResult` / `NotSupportedError` / `ParamError`），绝不返回空壳产品或空 `Table` 冒充。
7. **不删/不改历史证据**：`verified.json`(421)、`revived_cmds.json`(147)、`page_cmd_params.json`(477)、`raw_args.json`(37) 在本批**不动**；`ctl_map` 的 `verified` 布尔不重写（546 口径）；`research/unlocked/registry.json` 原样保留（只在产品化文档里引用）。
8. **不改 `README` 的生成块文字**（只能改生成函数的数据）；README 保持 **CRLF**。
9. **`tools/gate.py` 第 9 条**：无通道方法的源码体必须 `raise NotSupportedError`；不得新增"空值冒充不可用"的文本模式；`return []` 会被扫描点名。
10. **文档不写死易漂移数字**（除生成块与计数测试断言外）。

### 9.6 抽象/结构图（内嵌）

```mermaid
classDiagram
    direction LR
    class Client {
      +__init__(host, timeout, gap, cache, clock_probe, strict_symbols)
      +get(name, allow_empty, mapped, allow_dead, **kwargs) Dataset
      +call(cmd, ctl, params, retry, idle, allow_empty, allow_dead) Table
      +call_cmd(cmd, *, code, date, params, extra, retry, idle, allow_empty, allow_dead) Table
      +call_pb(cmd, ctl, args, tries) Any
      +products(domain, keyword) list~ProductInfo~
      +pb_products(domain, keyword) list~ProductInfo~
      +domains() list~str~
      +capabilities(instrument, keyword) list~Capability~
      +rate_stats() dict
      +last_call() dict
      +close() None
    }
    class _CatalogMixin {
      +_catalog() dict
      +_templates() dict
      +products(...)
      +pb_products(...)
      +domains()
    }
    class _GuardMixin {
      +_cmd_params(cmd, *, code, date, extra) Any
      +_check_dead_cmd(cmd, allow_dead) None
      +_check_empty_slots(cmd, params) None
      +_check_source_params(name, params) None
      +_pace() None
      +_note_limited() float
    }
    class _StateMixin {
      +_ensure() Session
      +_now() NowInfo
      +_prev_trade_date() str
      +_record_call(...)
      +last_call() dict
    }
    class _PipelineMixin {
      +_fetch(spec: _FetchSpec) Any
      +_stamp_table(table, cmd, ctl, ...) None
      +_make_table(cmd, cols, rows, primary) Table
    }
    class _DcApiMixin {
      +call(...)
      +call_cmd(...)
      +call_pb(...)
      +get(...)
      +_get_with_params(...)
      +_describe_product(ds) Dataset
    }
    class _KlineMixin {
      +get_bars(...) Bars
      +get_breadth(...) Series
      +get_minutes(...) Minutes
      +get_ticks(...) Ticks
      +get_indicators(...)
    }
    class _QuotesMixin {
      +get_quotes(...) Quotes
      +get_samples(...) Table
      +get_intraday_samples(...) Table
      +get_option_chain(...) Table
      +get_universe(...) Table
    }
    class _SectionsMixin {
      +get_finance(...) Table
      +get_f10(...) Table
      +get_order_book(...) Table
      +get_stock_tips(...) Table
      +get_intraday_signals(...) Table
    }
    class ctlmap {
      <<module>>
      +ctl_for(cmd) int|None
      +form_for(cmd) str
      +form_measured_for(cmd) str|None
      +params_best_for(cmd) Any|None
      +tier_for(cmd) str|None
      +status(cmd) str|None
      +channel_ok_for(cmd) dict|None
      +stats() dict
    }
    class Session {
      <<module>>
      +body_of(cmd, params) bytes
      +parse(payload) tuple
      +ask(ctl, cmd, args) bytes
      +ask_blobs(ctl, cmd, args) list~bytes~
    }
    class pb_api {
      <<module>>
      +PB: dict
      +call_pb(cmd, ctl, args, tries) Any
      +decode_any(blob, context) tuple
      +parse_pb_any(blob) Any
    }
    class products_json {
      <<data>>
      +products: 525
      +pb_products: 50
    }
    Client <|-- _CatalogMixin
    Client <|-- _GuardMixin
    Client <|-- _StateMixin
    Client <|-- _PipelineMixin
    Client <|-- _DcApiMixin
    Client <|-- _KlineMixin
    Client <|-- _QuotesMixin
    Client <|-- _SectionsMixin
    _DcApiMixin --> ctlmap : status/tier/form/params
    _DcApiMixin --> products_json : 读（只读缓存）
    _DcApiMixin --> Session : body_of/ask/parse
    _DcApiMixin --> pb_api : call_pb 通道
    _GuardMixin --> ctlmap : channel_ok/dead/form_measured
```

### 9.7 关键调用顺序（产品取数 + PB 通道）

```mermaid
sequenceDiagram
    autonumber
    participant U as 调用方
    participant C as Client(_DcApiMixin)
    participant G as _GuardMixin
    participant S as Session
    participant M as ctlmap
    participant P as products.json
    participant PB as pb_api
    U->>C: get("jjf10_ccxqy", code="510050")
    C->>P: spec = _products["jjf10_ccxqy"]
    C->>C: _fill(spec["params"], kwargs) → ["zcpzb","510050","",0,0]
    C->>G: _get_with_params → call(cmd, ctl=23, params)
    G->>M: status(cmd) / tier_for(cmd)
    alt status == "dead"
        G-->>U: raise NotSupportedError（含替代名）
    end
    G->>M: _check_empty_slots(cmd, params)（模板逐位比对）
    G->>S: body_of(cmd, params) → {"Params":[...]}
    G->>G: _pace()（进程级匀速闸门）
    G->>S: ask(ctl, cmd, args)
    S-->>G: raw bytes
    G->>S: parse(raw) → verdict/cols/rows/primary
    alt verdict == PASS
        G-->>C: Table
        C->>C: _stamp_table(...)（Provenance 不可变字段）
        C->>C: _describe_product(Dataset)（时效/data_date）
        C-->>U: Dataset(name="jjf10_ccxqy", table=Table)
    else verdict == EMPTY_RS 且 status == channel_ok
        G-->>U: raise EmptyResult("通道通/未解，不是命令不存在")
    end
    Note over U,PB: PB 通道（§3 表 B 行）
    U->>C: call_pb("pb_hq_nlp_db")
    C->>P: spec = _pb_products["pb_hq_nlp_db"]（cmd/ctl/params）
    C->>PB: call_pb(cmd, ctl=18, args=json.dumps(params))
    PB->>PB: _raw_send → decode_any → ("json", payload)
    PB-->>U: dict / (cols, rows)
```

---

## 10. 待明确事项（5 条，含默认决策）

| # | 事项 | 默认决策（不回复即按此执行） | 影响面 |
|---|---|---|---|
| 1 | **产品数口径与 PRD 预估不符**：对账后 `products` **525**（非 ~535、非 ≥530），`pb_products` **50**（≥48 ✓） | **按 525 / 50 执行**，并把 PRD 验收条款里的 `≥530` 改写成 `== 525`（理由：7 条已有具名方法 + 10 条是 PB/bare 通道不进 `get()`）。若坚持 ≥530，唯一合规路径是给 5 条 PB/bare 条目补 `sections` 解码器使其成为表格产品 —— 但那需要 registry 里没有的逐列语义证据，**不建议** | 验收清单第 3 项、README/总数、T06/T07/T33 |
| 2 | **`phbkf10_cpbd` 的双入口**：既有 `pb_products.phbkf10_cpbd`（00104 成分，raw）与新 `products.bkf10_cpbd`（00105 筹码变动榜，表格）同命令不同模式 | **保留两者**，在 `docs/productization-mapping-v0.4.md` 写明"00104 走 `call_pb("phbkf10_cpbd")` 原始通道；00105 走 `get("bkf10_cpbd")` 表格"，并给 pb 条目补 `note` 字段（说明它只服务 00104） | §3 #15、T06/T07/T10 |
| 3 | **`HQServ.PBSYSINFO`/`PBGPTips`/`PBDeepWarn` 的 `pb_specs` 补 `kind`**：unlock 的条目缺 `kind`，`pb_api` 会跳过 | **补 `"kind":"pb"` 与 `ctl_verified`**，并把 `PBDeepWarn` 从 `未打通` 删掉（已 VERIFIED）；若评审更倾向"不改 pb_specs 只改 pb_products"，则 fallback 是 `pb_products` 条目自带 `ctl`（`call_pb` 的 `use_ctl` 已支持），但 `PB` 字典里仍查不到 → `pb_api.call_pb` 的 `meta.get("kind")=="table"` 分支与 `ctl` 候选会退化，故采用补 kind | T03、§2.2 |
| 4 | **`agf10_cw_zyzbxqy` 的 jgid 是否给具名方法做自动解析**：PRD Q4 默认"仅具名方法内自动解析" | 本批**不做具名方法**：`products.agf10_cw_zyzbxqy` 带 `source` 元数据 + 文档写清取值方式（`c.get("zxts", code=…)` 第 3 列），`get()` 不做隐式网络调用（多一次 2.2s 往返 + 可能 -1002）。若后续用户反馈频繁，P1 再加 `get_agf10_cw_zyzbxqy(symbol)`（需同步 `aio.py`，受 `test_aio_parity` 约束） | §3 #37、T14 |
| 5 | **`ph_agf10_gzfx` 是否需要新增 `form_measured` 条目**（当前 ctl_map `params` 是抓包信封，`call_cmd` 会走"完整信封直通"发出 `CallName` 形态；实测 **base 也能出数**） | **不加**：`form_measured.json` 的收录门槛是"双源/重放硬证据"，unlock 的实测属第三类证据；产品 `get("agf10_gzfx")` 传 list 参数 → 前缀规则 base → 正确。仅在 `ctl_map` 该记录的 `note` 里写明"实测 base 出数；`call_cmd` 无参路径会直通信封（call），两者都能出数"（不改 `form`） | T03、T10 |

---

## 附录 A：给工程师的"照做"速查

```bash
# 0) 环境（沙箱）
python3 -m pytest tests -q -p no:pylama -m "not online"     # 基线全绿（主理人已跑）
python3 tools/gate.py                                       # 11 条
# 1) 合并（T01）
git switch -c refactor/v0.4-productization main
git merge --no-ff unlock/unsolved-20261221 -m "merge: 合入 unlock/unsolved-20261221 研究成果"
python3 tools/merge_catalog.py --check                      # T02
# 2) 数据（T06/T07 后自检）
python3 -c "import json;d=json.load(open('tdxdata/data/products.json'));print(len(d['products']),len(d['pb_products']))"   # 525 50
# 3) 对账
python3 tools/verify_v0_4.py                                # T33（45/13/3 + 525/50 + 802/546/40）
# 4) 重构后
wc -l tdxdata/client.py                                     # ≤ 520
python3 tools/check_imports.py                              # T22
# 5) 性能（基线与对比）
python3 tools/bench.py --save /tmp/bench_base.json          # 在 main 的 worktree 跑
python3 tools/bench.py --compare tools/bench_baseline_0.3.0.json --strict
# 6) 发布
python3 -m pip wheel . --no-deps --no-build-isolation -w dist
python3 tools/verify_release.py
```

**常见坑（都踩过）**
1. `pytest` 必须带 `-p no:pylama`（沙箱里 pylama 插件缺 `pkg_resources`）；CI 里不必带（那里没这插件，带了也无害）。
2. README 是 **CRLF**，改完别顺手 LF 化（`test_readme_keeps_crlf_line_endings`）。
3. `test_*.py` 里不能出现 `Client(` / `Session(` / `AsyncClient(` 字面量（gate 第 7 条）。
4. `HQServ.PBSample` 的 `form=pb_raw`：`call_cmd("HQServ.PBSample")` 会抛 `ProtocolError`（这是**设计**，指路 `get_intraday_samples`），不要"顺手兼容"。
5. `params_best_for` 的第 3 档会返回**抓包信封**（`{"CallName":…,"Params":…}`）—— 产品 `get()` 走 `products.json` 的 list 参数、不走它；`call_cmd` 无参路径才走。别把信封拆开。
6. `ctlmap.stats()` **不要**加 memo（`tests/test_ctlmap.py` 依赖 monkeypatch 后立即生效）。
7. 新增 `products` 条目的 `ctl` 必须与合并后的 `ctl_map` 完全一致（`test_registry_consistency` 逐条比）；`queryRecommendedKeywords` 41→42 是唯一要改的既有条目。
8. `HQServ:hq_nlp_*` 的 bare 形态：`base` 回 `{}`（空 dict 不报错！）—— 测试断言必须比"是否拿到预期列"，不能只断言"没异常"。
9. `DataAggregation.queryBigDataEffect` 的 `year` 必须是 **int**（字符串会失败）；`_fill` 会把占位符变 str，所以**不要**为它造占位符。
10. `pb_specs` 新增条目**必须带 `kind`**，否则 `pb_api._load_specs()` 静默跳过（最难查的一类）。

---

## 附录 B：实施结果（阶段 G 收口，2026-12-23）

> 分支 `refactor/v0.4-productization`（未 push、未合 main）；版本 0.4.0；每任务一个 commit。
> **所有数字均为本机实测**（`python3 3.11.1`，离线）。

### B.1 条数与规模

| 项 | 0.3.0 | 0.4.0（实测） | 守卫 |
|---|---|---|---|
| `products` | 502 | **525**（+23 VERIFIED 表格） | `tests/test_core.py`、`tests/test_v0_4_products.py`、`tools/verify_v0_4.py` |
| `pb_products` | 40 | **50**（+10 PB/bare） | `tests/test_v0_4_pb.py`、`tools/verify_v0_4.py` |
| `ctl_map` | 800 | **802** | `tools/gate.py` 第 4/5 条、`tests/test_ctlmap.py` |
| `ctl_map.verified` / `verified_rows` | 537 / 421 | **546 / 422** | 同上 |
| `dead` | 37 | **39**（+3 旧名/备用名，−1 `tjcb_sy` 证伪移出：40→39） | `tests/test_dead_cmds.py`、`tests/test_unlock_registry.py` |
| `channel_ok` | — | **13**（`channel_ok.json`） | `tests/test_channel_ok.py` |
| unlock 口径 | — | **61 = 45 VERIFIED / 13 CHANNEL_OK / 3 DEAD** | `tests/test_unlock_registry.py`、`tools/verify_v0_4.py`（20/20 PASS） |
| `tdxdata/client.py` | 3904 行 | **514 行**（门面 ≤520） | `tests/test_client_split.py`、`tools/gate.py` |
| `tdxdata/_client/` | — | **10 文件 / 8 mixin** | `tests/test_client_split.py`、`tools/check_imports.py`（0 违规） |
| 离线测试 | — | **2036 passed**（`-p no:pylama -m "not online"`） | README 徽章活对账：`tests/test_readme_counts.py` |
| 依赖 | 纯标准库 | 纯标准库（`requires` 空） | `tools/verify_release.py`（13/13 PASS） |

### B.2 性能指标（`tools/bench.py --compare tools/bench_baseline_0.3.0.json`）

| 指标 | baseline(0.3.0) | 0.4.0 实测 | 比值 | 阈值 | 判定 |
|---|---|---|---|---|---|
| `import_ms` | 43.299 | 34.9–36.2 | **0.81×** | ≤0.90× | PASS（阶段 G 懒导出补救，见 PERF.md §五） |
| `parse_us` | 93.804 | 58.0–60.4 | **0.62×** | ≤0.85× | PASS |
| `parse_union_us` | 16.049 | 10.6–11.2 | **0.66×** | ≤0.85× | PASS |
| `get_cache_hit_us` | 117.910 | 116–122 µs | — | ≤1000 µs | PASS |
| `build_body_us` | 9.633 | 7.33 | **0.76×** | ≤0.90× | PASS |
| `pb_decode_us` | 450.948 | 300–315 | **0.67–0.70×** | ≤0.90× | PASS |
| `mem_mb` | 0.163 | 0.167 | **1.02×** | ≤1.20× | PASS |

`--strict` 退出码 **0**（7/7 达标）。额外微基准（不在 7 项内）：`datacenter.unwrap` 0.28×；
`catalog+templates` 冷启动 0.76→0.88 ms（无收益，如实记录）。口径与诚实标注见 `docs/PERF.md` §五-5.4：
`import_ms` 的收益来自把 `tdxdata.client`（≈30 ms）从 import 期**推迟**到首次访问 `Client`
（PEP 562 `__getattr__`，与既有 `AsyncClient` 同机制），**不是**让客户端首个请求更快。

### B.3 门禁与发布

| 命令 | 结果 |
|---|---|
| `python3 -m pytest tests -q -p no:pylama -m "not online"` | **2036 passed**，6 warnings（均为既有 UserWarning） |
| `python3 tools/gate.py` | **9 PASS / 1 FAIL / 1 SKIP**：FAIL 仅第 7 条「单元测试」——沙箱 pylama 插件缺 `pkg_resources`（环境问题，仓库命令带 `-p no:pylama`）；SKIP 为第 8 条真机冒烟（默认离线）；第 3 条 525、第 4 条 523/523（pb 50/50）、第 5 条 525/525、第 10 条 525、第 11 条 98/98 |
| `python3 tools/verify_v0_4.py` | **20/20 PASS** |
| `python3 tools/check_imports.py` | **0 违规** |
| `python3 tools/verify_release.py` | **13/13 PASS**（wheel 0.4.0：版本双路一致 / Requires 空 / 525·50 / py.typed / 9 catalog json / CLI） |
| `docs/PERF.md` / `docs/RELEASE.md` / `docs/productization-mapping-v0.4.md` | 定稿（映射表 45 行 + 合计 P23/B10/M7/R5） |
| `接口维护总册.md` | §2 重生成 575 行（525+50）、§3 补 8 条 PB 详解、§5 收敛（13 落地 / 87 在册）、新增 §8 unlock 45/13/3 |

### B.4 阶段 G 新增测试与工具

* `tests/test_readme_counts.py`（12 条）：README 徽章/正文计数 == `products.json` / `ctlmap.stats()` / `domains` 实际；
  测试徽章用子进程 `pytest --collect-only` 做**活对账**（加测试不改徽章就红）；旧数字残留扫描。
* `tests/test_compat_0_3.py`（13 条）：0.3.0（`e77ecae`）公开面快照固化 —— `__all__` 54 项只增不减、
  `Client` 51 个公开成员名 + 签名逐字不变、errors 直系基类、`Table/Bar/…` dataclass 字段与
  `Series` 等容器属性、`MIGRATIONS` 4 条不倒退。**实测 0.3.0 与 0.4.0 公开面完全一致**。
* `tests/test_error_semantics_v0_4.py`（84 条）：channel_ok 空（`EmptyResult`+「通道通」）、
  dead 旧名（`NotSupportedError`+「已知替代」+0 请求）、缺 jgid（`ParamError`+`source.how`+0 请求）；
  23 条新产品 `params` 的逐位出处（`PARAM_PROVENANCE`：占位符白名单 / 每一位被引用 /
  基金码·板块码必须字面量且 `code=` 填充不改写）。
* `tools/verify_v0_4.py`：45/13/3 + 产品/目录/文档计数只读对账脚本。

### B.5 遗留问题（如实）

1. **gate 第 7 条环境 FAIL**：沙箱 `pylama` 插件 `pkg_resources` 缺失（非仓库问题；CI 或卸该插件即绿）。
2. **`import_ms` 的达标依赖懒导出**（见 B.2 / PERF.md §五）：若要"真正"降低 import 成本，需动
   `models`/`dataclasses` 这条根（改公开模型表达方式），属独立任务；本轮不做。
3. **`total 802` 之外仍有 87 条未登记命令**（原 111 条中 24 条已定性；见总册 §5.3）——留待后续批次。
4. **`ctlmap`/`dead` 若干 docstring 里仍写旧数（37/38 条）**：只影响注释文案，不影响逻辑与门禁；
   本轮未批量改（避免扩大 diff）。
5. **`docs/PERF.md` §二 的 0.3.0 基线取法**：`/tmp/tdx_030` worktree 已移除，要复采需
   `git worktree add /tmp/tdx_030 e77ecae`（`bench_baseline_0.3.0.json` 已入仓，一般不需要）。
6. **主理人/用户侧未做**：不 push、不合并 main、不开 PR（按任务要求留人工）。

---

## 附录 C：QA 独立验收缺陷修复（2026-12-23）

QA 严过关以 `tests/test_qa_v0_4.py`（86 用例，纯离线、零真实网络）复现 7 红并给出 6 项缺陷。
逐项修复如下（每项一个 commit；**未删改 QA 断言的任何一条**；测试数 2036 → **2122 collected**）：

| # | 缺陷（QA 报告） | 修复（commit） | 证据 / 结果 |
|---:|---|---|---|
| 1 | 【高】`call_pb("pb_deepwarn")` base64(protobuf) 回包抛 `EmptyResult`；`call_pb("pb_moregpdata")` 管道文本被 `decode_any` 误判成 pb tree | `pb_specs.json` 给这两条登记 `response="raw"`（+补 `HQServ.PBMoreGPData` 条目，`kind="raw"`）；`pb_api._load_specs` 透传；`call_pb` 在 `decode_any` **之前**分流：`response=="raw"` 且非空 → 原样返回 `bytes` | 契约出处 arch §2 表 14/28（"`decode_any`→`("raw", bytes)`，按 `|`/换行切"、"call_pb 先落 raw，再 b64decode+decode_any"）；既有 21 条 PB 行为不变（`test_v0_4_pb.py` 全绿）；红→绿 2 条 |
| 2 | 【中】PEP 562 懒导出不完整：缺 `__dir__`、`tdxdata.capabilities` AttributeError、`AsyncClient` 未缓存 | `__init__.py` 引入 `_LAZY_CLIENT/_LAZY_CAPABILITIES/_LAZY_INVARIANTS` 同一份清单，`__getattr__` 覆盖 `capabilities`/`client`/`invariants` 子模块与全部 `__all__` 名、命中写回 `globals()`（含 `AsyncClient`）；补 `__dir__()` = globals ∪ `__all__` ∪ 懒清单；`capabilities.py` 补 `capabilities_markdown` 模块级同名入口 | `dir(tdxdata)` 含 `Client`/`CAPABILITIES`/`capabilities`/`client` 等；import 期 `tdxdata.client`/`tdxdata.capabilities` 仍不在 `sys.modules`；`import_ms` 0.81× 未退化；红→绿 2 条 |
| 3 | 【中】`tools/merge_catalog.py --check` 退出 1（T07b 移出 `tjcb_sy` 未登记） | 新增 `INTENTIONAL_REMOVALS = {"dead_cmds.json": {"CWServ.ph_tdxdatacenter_tjcb_sy": "T07b：…（40→39）"}}`；`check_invariants` 扣掉已登记键并在摘要里打印「有意移除（已登记）1 条 ← 理由」，**未登记丢键仍报红** | `--check` 退出 0 且输出含「未丢键」「有意移除（已登记）」；`pb_specs` 现 23 条（22 + PBMoreGPData）为合法叠加；红→绿 1 条 |
| 4 | 【低】文档/文案旧数（README `pb_products` 40、RELEASE `1926 passed`/`10 条门禁`、`_client/dc_api.py` 800/524/37、`helpers.py` 37/800、`catalog.py` 40、`aio.py` 40、`__init__` 800） | 全部以实际数据为准统一：README 40→50（保持 CRLF 字节替换）；RELEASE 2122 passed / 11 条门禁；`dc_api` 802/527/39、`helpers` 39/802、`catalog`/`aio` 50、`__init__` 802 | 红→绿 2 条 |
| 5 | 【低】5 条 registry VERIFIED 的 `ctlmap.status()` 为 `None`（`gzzc_ggxq_gzzs`/`queryBigDataEffect`/`queryRecommendedKeywords`/`agf10_slsqy`/`phbkf10_cpbd`）→ `cmds --status verified` 漏列 | **不改**两个冻结计数（`verified` 546 / `verified_rows` 422）：在这 5 条 `ctl_map` 记录上挂 `verified_evidence`（逐条写实测出处），`status()` 第 3 档认 `verified or verified_evidence`；`verify_v0_4.py` 的 45 条主入口核对**加上** `status()=="verified"`（仍 20 项） | 45/45 VERIFIED 命令 `status()=="verified"`；`tdxdata cmds --status verified` 552 条（546 布尔 + 5 evidence + 1 `tjcb_sy` 已在 422 内按 `verified.json` 计）；`channel_ok`/`dead` 优先级未动（`test_ctlmap`/`test_channel_ok` 全绿） |
| 6 | 【备注】`CWServ.ph_tdxdatacenter_dzjy_kzzxq` 目录标 `form=call` 但无实测证据、`get()` 实发 base | 按证据统一：`ctl_map` 该条 `form: call → base` + `form_note` 记档（unlock `args_final={"Params":…}` 出 8×N；旧 `call` 仅 tap JS 单源）；`form_measured.json` 仍 21 条不动（行为零变化：`body_of` 走 `CWServ.` 前缀规则本来就发 base） | `stats().forms` = `{base:780, call:11, bare:10, pb_raw:1}`；`test_ctlmap` / `test_v0_4_products` / arch §2 表 / 映射表 / `tools/catalog/05-接口目录.md` 同步 |

**修复后复核**：`pytest tests -q -p no:pylama -m "not online"` → **2122 passed**（`test_qa_v0_4.py` 86/86 全绿）；
`tools/verify_v0_4.py` 20/20 PASS；`tools/check_imports.py` 0 违规；`tools/merge_catalog.py --check` 退出 0；
`tools/bench.py --compare tools/bench_baseline_0.3.0.json --strict` 退出 0（`import_ms` 0.81× ≤ 0.90×）；
`tools/gate.py` 通过 9 / 失败 1（第 7 条环境 pylama，与 B.5-1 同）/ 跳过 1（真机）。

**取舍记录**：缺陷 5 的另一种做法是"往 `verified.json` 补 5 条 / 给 `ctl_map` 打 `verified: true`"——但那会把
冻结数 422 → 427、546 → 551，需要连带改 QA 的计数断言（不许改）；故走 `verified_evidence` 这条**不改计数、
只补口径**的路。缺陷 6 的"往 `form_measured.json` 补 base"同理会让 21 → 22（QA 冻结 21），故改目录 `form`。
