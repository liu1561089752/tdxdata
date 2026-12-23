# PRD：tdxdata 两分支成果全量产品化 + 重构（v0.4）

| 项 | 内容 |
|---|---|
| 文档版本 | v0.4（简单 PRD） |
| 语言 | 简体中文 |
| 编程语言 / 技术栈 | Python 3.10+，纯标准库（socket/struct/zlib/json），打包 setuptools，测试 pytest |
| 项目名 | tdxdata |
| 目标版本 | `0.4.0`（`tdxdata/_version.py` 单源，当前 `0.3.0`） |
| 分支输入 | `main`（e77ecae，0.3.0 已产品化主干） + `unlock/unsolved-20261221`（965ae62，研究分支） |

## 1. 原始需求复述

「根据仓库的两个分支代码，进行全量产品化和重构，需要注意做出来的产品是一个 python 用 python 标准库实现的高性能金融数据获取工具，后期会发布成 python 库。」

现状基线（已核实）：
- 主干：`tdxdata/` 49 个 `.py`、`tests/` 87 个 `.py`（README 标 1816 tests passed）；`tdxdata/data/products.json` 有 `products` 502 条 + `pb_products` 40 条；`tdxdata/sections/` 八个产品化模块（boards/f10/finance/flow/macro/mapping/pb_channels/xdxr）；公开面见 `tdxdata/__init__.py::__all__`；CLI `tdxdata.cli:main`；`pyproject.toml` 中 `dependencies = []`、`requires-python = ">=3.10"`、动态版本指向 `tdxdata._version`。
- 研究分支：`research/unlocked/registry.json` 共 61 条（45 VERIFIED / 13 CHANNEL_OK / 3 DEAD）；改动了 `tdxdata/_engine/catalog/` 下 4 个文件：`ctl_map.json`（802 命令，verified 546 vs main 537，含 2 条目录外命令 `DataAggregation.queryCardInfoContainPB`、`CWServ.ph_tdxdatacenter_gzzc_ggxq_gzzt`）、`dead_cmds.json`（+3）、`form_measured.json`（+43 行差异）、`pb_specs.json`（+774/-? 行差异）。
- 已知缺口：45 条 VERIFIED 中 40 条不在 `products.json`，其中 8 条已在代码中出现但未产品化（`CWServ.tdx_vote`、`DataAggregation.queryBigDataEffect`、`CWServ.ph_tdxdatacenter_cb_tjcb`、`CWServ.ph_agf10_gzfx`、`HQServ.PBSample`、`HQServ.PBTickEx`、`CWServ.ph_agf10_cw_zyzbxqy`、`HQServ.FXT`）；13 CHANNEL_OK、3 DEAD 未登记；两分支 catalog 有格式重排 + 45 条实测 ctl/form/note 更新需合并；实测勘误（★ctl 26→23、bare 形态、jgid 辅助参数）需吸收。

## 2. 产品定义

### 2.1 产品目标（3 条，正交）

1. **成果不丢**：把 unlock 分支解出的 45 条实测可出数接口、546 条 verified ctl、13+3 条负面结论全部收进主线产品层与目录层，一条不漏、可追溯。
2. **产品化可调用**：新增能力统一走既有产品化入口（`Client.get()` / 具名方法 / `call_pb()`），有参数约定、返回类型、错误语义与离线测试，用户不需要懂 ctl 和原始命令名。
3. **可发布的库**：`0.4.0` 满足 `pip install` 即用（wheel/sdist、零第三方依赖、py.typed、CLI、文档/CHANGELOG 同步），不破坏 0.3.0 公开 API，性能不劣化。

### 2.2 用户故事（5 条）

1. 作为量化研究员，我想在 `Client()` 里直接取到新解出的基金 F10 / 大数据选股 / 主题估值等接口数据（如 `ph_jjf10_ccxqy`、`ph_tdxdatacenter_dsjxy`、`ph_tdxdatacenter_zttz_xqy`），以便不想再手写 `call_cmd(cmd, ctl, params)`。
2. 作为 Python 开发者，我想 `pip install tdxdata` 后只 `import tdxdata` 就能用（零第三方依赖、Python 3.10+），以便内网/受限环境也能部署。
3. 作为使用者，我想用 `AsyncClient` 并发或批量拉取多只股票/多个产品，且与同步 API 行为一致、性能足够，以便做全市场扫描。
4. 作为从 0.3.0 升级的老用户，我希望原有 `get()` 产品名、方法签名、模型与异常层次保持不变，以便升级不改业务代码。
5. 作为维护者，我想目录（`ctl_map.json`）和产品表（`products.json`）的合并有机械规则和门禁校验，以便后续再合分支不会再丢实测数据。

## 3. 需求池

统计：**P0 11 条 / P1 8 条 / P2 4 条，合计 23 条**。优先级口径：P0 必须（不做不能发布）/ P1 应该（不阻碍发布但明确排期）/ P2 可选。

### P0（Must have，11 条）

| ID | 需求 | 为什么 | 验收口径 |
|---|---|---|---|
| P0-1 | **分支合入策略**：以 `main` 为基线合入 `unlock/unsolved-20261221`（merge 或 cherry-pick 均可，保留 `research/unlocked/` 作为溯源证据）；合入后 `main` 同时含主干产品层与研究分支目录数据。 | 两分支成果割裂，不合并则 45 条实测成果只活在研究分支。 | `git merge-base --is-ancestor unlock/unsolved-20261221 main` 或明确记录 cherry-pick 清单；`research/unlocked/{README.md,registry.json,pb_request_builders.json}` 在 `main` 存在；`pytest -m "not online"` 全绿。 |
| P0-2 | **catalog 四方文件合并（不丢实测）**：`ctl_map.json`、`form_measured.json`、`dead_cmds.json`、`pb_specs.json` 以「unlock 的实测 ctl/form/note/args 覆盖同键 main 值，main 独有条目/格式全部保留」为规则做键级合并；JSON 规范化后落盘。 | 两分支存在格式重排 + 45 条实测更新，直接 `git checkout --theirs` 会丢 main 独有内容。 | 合并后 `ctl_map.json.commands` **802 条**，`verified` 计数 **546 条**；合并前后做键集合对账：main 键 ⊆ 合并键、unlock 键 ⊆ 合并键；抽查 `CWServ.ph_jjf10_ccxqy` ctl=23、`DataAggregation.queryBigDataEffect` ctl=36、`HQServ.hq_nlp_db`/`HQServ.FXT` form=bare；`tests/test_ctlmap.py` 与 `tools/gate.py` 通过。 |
| P0-3 | **产品化映射规则（写进文档 + 代码单一实现）**：45 条 VERIFIED 逐条归类：① 表格型（ResultSets 或 ListHead/List 可归表）→ 进 `products.json`；② 非表格/裸 protobuf → 进 `pb_products`（或复用既有具名方法）；③ 已在方法层的（`PBSample`→`get_intraday_samples`、`PBTickEx`→`get_ticks`）只补登记与测试，不重复造产品。 | 用户明确要「全量产品化」并要求可扩展到 Python 库；口径不统一会出现同一命令三套入口。 | 产出映射表（40+ 条旧缺口 + 8 条代码内条目逐条结论）；`products.json` 从 502 → **约 535 条**（表格型实测条目全入，最终数以对账表为准）；`pb_products` 从 40 → **约 48 条**；**45/45 条都有且仅有一个主入口**（`get(name)` / `pb_products` key / 具名方法三选一，可叠加 `call_pb` 兜底）。 |
| P0-4 | **具名方法 vs `get("name")` 的取舍规则**：高频/带结构化模型/需翻页或多结果集/需要辅助参数解析的条目给具名方法（示例：`HQServ.FXT` 已存在 `client.py` 调用点、`ph_jjf10_reits` 多形态）；其余表格产品一律进 `products.json` 走 `get("name")`，不新增方法。 | 避免 45 条新增 45 个方法导致 API 面膨胀；保住「按名字取数」的主路径。 | 每条结论写在映射表「入口」列；新增具名方法数 ≤ 5 且逐条给出理由；`__all__` 只新增必要符号；新增 `get()` 产品名全部可在 `Client.get()` 调通。 |
| P0-5 | **参数与占位符规则**：沿用 `products.json._meta` 既有约定——股票代码槽 `@code@`、日期槽 `#date#`；基金代码（510050）、板块码（880703/881001）、子模式码（`00101`/`zcpzb`/`xmgs`）、分页位、期货合约**保持字面量不替换**；内部 id 参数（`ph_agf10_cw_zyzbxqy` 第 1 参 `jgid=gssh0600519`，来自 `CWServ.ph_agf10_zxts` ctl=22）标注为「辅助参数」，产品化时提供解析/说明（方法内部可自动查，或 `get()` 文档写明取值方式）。 | 仓库既有反例：基金码误用 `@code@` 会静默查错标的（不报错、回别人数据）。 | 45 条新增参数逐位有出处（registry `args_final` / `result` 或 `page_cmd_params.json`）；新增产品中不出现「基金码/板块码被写成 `@code@`」；带辅助 id 的条目在产品说明中有 `source_cmd` 字段或方法注释。 |
| P0-6 | **实测勘误吸收**：`★ctl 勘误`（如 `ph_jjf10_ccxqy` 26→23、`queryBigDataEffect` 35→36）、形态勘误（`hq_nlp_db`/`FXT`/`SymbolFinder` 为 bare 裸 JSON 非 base；`ph_agf10_gzfx` 为 base 非 call）、调用名用点号/冒号差异（`HQServ:PBTipinfo` vs `HQServ.PBTipinfo`）。 | 不吸收则新增接口调不通或走错形态；`call_cmd` 依赖 ctl 与 form。 | 每条勘误在 catalog 与产品/测试中有落点；`tests/test_form_consistency.py` 通过；新增 45 条每条至少有 1 个 offline 契约测试使用实测形态（含 bare 形态样例）。 |
| P0-7 | **13 CHANNEL_OK 处理**：**不登记为产品、不提供具名方法**；仅在目录层标注 `channel_ok`（ctlmap 状态/文档清单），保证 `call_cmd` 能查到 ctl、调用返回空表时落 `EmptyResult` 语义而不是「命令不存在」。 | 通道通但未出数，产品化会暴露「能调但永远空」的假产品，损害 502 产品的可信度（README 承诺「取不到会明确抛异常，不返回假数据」）。 | 13 条在目录/文档中有清单及原因；不出现在 `products.json` 与 `pb_products`；`get()` 不可取；有测试断言 13 条不在产品表；`call_cmd` 查得到 ctl。 |
| P0-8 | **3 DEAD 处理**：写入 `dead_cmds.json`（37 → 40 条）并在 README/文档「已知限制」标注旧名已被 v2/子命令替代（`tfp`→`tfp_v2*`、`cgfx`→`cgfx_*`、`hq_nlp_outer_live`→`hq_nlp_app_hundred_high`）。 | 负证据要留痕，避免后人重复攻坚；用户调用旧名应拿到明确错误。 | `dead_cmds.json` 含 3 条且总数 40；`ctlmap.tier_for()` 返回 dead；对旧名调用抛 `NotSupportedError`（或既有 dead 语义）；README 已知限制有条目。 |
| P0-9 | **公开 API 兼容承诺**：0.3.0 的 `__all__` 符号、`Client`/`AsyncClient` 既有方法签名与返回模型（`Bar/Table/Series` 等）、异常层次、`ctlmap` 导出全部保留；不删除、不改名、不改语义。 | 用户要发库，minor 升级必须平滑；`__init__.py` 注释已声明包级命名空间是已发布契约。 | `tests/test_core.py::test_public_exports_complete` 通过；0.3.0 时期测试全绿；`__all__` 只增不减（diff 检查）；无既有方法签名变化。 |
| P0-10 | **内部重构**：`tdxdata/client.py`（3904 行）按职责拆分（建议：产品解析/调度、行情与 PB 通道、各域产品方法），`sections/` 8 个模块保持对外注册方式不变，catalog 加载统一走 `_engine/ctlmap.py`；新增 45 条产品不往 `client.py` 堆分支，改由产品表 + 解析规则驱动。 | 3904 行单文件 + 45 条新接口会让维护成本失控；后续发布库需要清晰模块边界。 | `client.py` 行数下降（目标 ≤ 2000 行且职责单一）；公开导入路径不变（`tdxdata.Client` 等）；无循环导入；`python -c "import tdxdata"` 成功；`tools/gate.py` 通过。 |
| P0-11 | **发布就绪**：版本升 `0.4.0`（`_version.py` 单源，`pyproject` 动态读）；`dependencies = []` 保持；`py.typed` 与 `package-data` 含新增 json；wheel/sdist 可构建可安装；CHANGELOG 0.4.0 条目；README 产品数/能力表/索引同步；CLI 与 CI（Python 3.10–3.14 × ubuntu/windows）通过。 | 「后期会发布成 python 库」的硬前提；数字不一致会误导用户（README 已多处写 502/40）。 | `python -m build` 产出 wheel；新建 venv `pip install dist/*.whl` 后 `import tdxdata`、`tdxdata --help`、调用 `get()` 成功；`pip show tdxdata` 的 Requires 为空；`tdxdata.__version__ == "0.4.0"` == `importlib.metadata.version("tdxdata")`；CHANGELOG 有 0.4.0；README 徽章/正文产品数更新；CI 全绿。 |

### P1（Should have，8 条）

| ID | 需求 | 为什么 | 验收口径 |
|---|---|---|---|
| P1-1 | **性能：解析与目录加载热点**：产品表/目录 json 懒加载或缓存；热路径避免重复 `json` 解析与重复线性扫描；解析器复用。 | 用户明确要「高性能」。 | 相对 0.3.0 基线：`import tdxdata` 耗时 ≤ 0.9×；稳态单次 `get()`（命中缓存）≤ 1 ms；未命中网络调用下本地解析耗时占比 ≤ 10%；常驻内存增幅 ≤ 1.2×。 |
| P1-2 | **高性能拉取：并发与批量**：保持既有 IP 配额约束（`concurrency` 默认 1 不放开），优化批量取多个产品/多标的的调度（复用连接、批量 API 与 `AsyncClient` 对齐）；新增 45 条中的批量/翻页形态（如 `PBSample` 一只一次）在文档标注成本。 | 不突破服务端限流的前提下给出可用的吞吐。 | `tests/test_aio_parity.py` 通过（同步/异步同结果）；批量取 10 个产品耗时 ≤ 1.05× 0.3.0 同类基线；限流/并发默认值不变且有测试守卫。 |
| P1-3 | **可发现性**：`ctlmap` 能查询新增状态（`channel_ok`）；CLI 支持列出/搜索产品（含新增）；`capabilities.capabilities_markdown` 与 `domains.py` 域统计含新增条目。 | 用户要发现 535 个产品/45 条新接口，不能只靠 README 大表。 | `ctlmap.status(cmd)` 可区分 verified/measured/channel_ok/dead；CLI 列表含新增产品；`domains` 统计总和 = `products.json` 条数；有测试。 |
| P1-4 | **类型与文档字符串**：新增具名方法带完整类型注解与 docstring；`get()` 新产品在 README 附录 A16 索引中生成。 | 发布为库后 IDE 补全与文档是门面。 | 新增公开函数 100% 有注解；README 附录 A16 条数 = `products.json` 条数（由脚本生成，勿手改）。 |
| P1-5 | **命名与弃用**：新增产品名遵循既有 snake_case 短名风格（与同族一致）；如需调整旧名，走 `_deprecation.py` 的 `DEPRECATED_API`/`MIGRATIONS` 登记，不直接改名。 | 0.3.0 已立弃用机制（ENG-008），不能绕过。 | 新名不冲突、不大小写混用；`MIGRATIONS` 表与实际一致；`tests/test_deprecation.py` 通过。 |
| P1-6 | **新增产品域分类**：45 条新增按 `domains.py::domain_of()` 归域，统计写入 `products.json._meta`。 | 域统计是 README/文档数据来源，漏分会导致统计和文档对不上。 | `_meta` 域统计与 `products.json` 实际一致；`tests` 校验。 |
| P1-7 | **错误语义一致性**：CHANNEL_OK 空回包、DEAD 旧名、辅助 id 缺失（如 `jgid` 查不到）分别落 `EmptyResult` / `NotSupportedError` / `ParamError`，不返回假数据。 | 库的核心承诺是错误分级明确。 | 三类错误各有 1 个离线测试；`docs/ERROR-CODES.md` 更新。 |
| P1-8 | **计数防漂移**：README/CHANGELOG/文档里的产品数、测试数、命令数由脚本或测试断言校验。 | 现状数字分散在 README 多处 + 徽章 + `_meta`，易过期。 | 存在 1 个离线测试断言 `products.json`/`pb_products` 条数与 README 徽章/正文一致；不一致即 FAIL。 |

### P2（Nice to have，4 条）

| ID | 需求 | 为什么 | 验收口径 |
|---|---|---|---|
| P2-1 | 产品别名（同义短名映射到同一产品），解决同族命名歧义。 | 降低记忆成本。 | 别名表进 `products.json`，`get()` 支持且文档标注。 |
| P2-2 | 性能基准脚本入 `tools/`（`bench.py`），可重复跑并输出基线对照。 | 后续每次发布可对比。 | 脚本可离线跑，输出 QPS/耗时/内存。 |
| P2-3 | 一次性批量产品取数实验接口（多产品多参数，内部并发/排队）。 | 全市场扫描场景提速。 | 原型 + 文档，不破坏现有 API。 |
| P2-4 | PyPI 发布流程文档（Trusted Publishing / 版本号检查清单）。 | 后期发布成库需要流程。 | `docs/RELEASE.md` 步骤可照做。 |

## 4. 非功能需求与约束

1. **纯标准库、零第三方依赖**：`pyproject.toml` 的 `dependencies = []` 不得变；运行时不得新增 import 非标准库（`dev` 可选依赖 pytest 除外）。
2. **Python 3.10+**：不得使用 3.11+ 专有语法/API；CI 覆盖 3.10–3.14 × ubuntu/windows。
3. **不破坏 0.3.0 既有公开 API**：`__all__` 只增不减；既有方法签名/返回模型/异常层次不变。
4. **性能不劣化**：以 0.3.0 为基线，见 P1-1 / P1-2；网络限流、`concurrency` 默认值不得擅自放开。
5. **可追溯**：每条新增产品/目录条目必须能回溯到 `research/unlocked/registry.json` 的 cmd + 实测证据。
6. **测试全绿**：`python -m pytest -q -m "not online"` 与 `python tools/gate.py` 通过；新增逻辑有离线测试，不依赖真实网络。
7. **不造假数据**：无数据/通道不可用一律抛既有异常，不返回空壳产品。

## 5. 验收标准（可检查清单）

- [ ] `main` 已包含 `unlock/unsolved-20261221` 分支成果，`research/unlocked/` 留存。
- [ ] `ctl_map.json` 命令数 802、verified 546；`dead_cmds.json` 40 条；两分支键集合无丢失。
- [ ] 45 条 VERIFIED 全部有唯一主入口（`get()` / `pb_products` / 具名方法），映射对账表完整；`products.json` ≥ 530 条、`pb_products` ≥ 48 条（以对账表最终数为准）。
- [ ] 13 条 CHANNEL_OK 仅目录标注、不在产品表；3 条 DEAD 已入 `dead_cmds.json` 且文档标注。
- [ ] 勘误全部吸收（ctl 勘误、bare 形态、辅助 jgid 参数）。
- [ ] `tdxdata.__version__ == "0.4.0"` 且与 `importlib.metadata` 一致；`dependencies` 为空。
- [ ] `python -m build` 成功；新 venv 安装 wheel 后 `import`、CLI、`get()` 可用。
- [ ] `pytest -m "not online"` 全绿 + `tools/gate.py` 通过；CI 矩阵（3.10–3.14）全绿。
- [ ] README（产品数/能力表/附录 A16）、`接口维护总册.md`、`CHANGELOG.md`、`docs/ERROR-CODES.md`、`docs/VERIFICATION.md` 同步更新。
- [ ] 公开 API 兼容测试通过；`client.py` 拆分后公开导入路径不变。

## 6. 待确认问题（5 条，标注默认建议）

1. **版本号**：默认 **0.4.0**（新增能力 + 内部重构，不破坏公开 API）；若要求「重构后仍算预发布」可用 0.4.0rc1。是否认可 0.4.0？
2. **合并方式**：默认在 `main` 上做一次 merge commit（保留分支历史与 61 条 registry 溯源），再在其上提交产品化/重构；还是只 cherry-pick 目录与 registry？
3. **CHANNEL_OK 是否未来升级为产品**：默认当前不登记为产品，只在目录打 `channel_ok` 状态；后续参数解开再转产品（保留状态字段以便迁移）。是否接受？
4. **辅助 id 参数（jgid 等）的取值方式**：默认不新增隐式网络调用（`get()` 不自动多打一次 `ph_agf10_zxts`），而是在产品说明标注 `source_cmd`，并仅在具名方法内做一次自动解析；是否要求 `get()` 也自动解析？
5. **产品数量口径**：默认「1 个 VERIFIED 命令 + 1 个主形态 = 1 个产品」，同一命令的多子模式（如 `ph_jjf10_reits` 的 `xmgs`/`xmgk`）不拆成两个产品，只在参数说明中列出；是否需要拆子产品？
