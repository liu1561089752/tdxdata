# 性能（v0.4 阶段 E）—— 指标、做法与结论

> 测量脚本：`tools/bench.py`（离线、零第三方依赖、零网络）。
> 基线：`tools/bench_baseline_0.3.0.json`（在 `git worktree add /tmp/tdx_030 e77ecae` 里用同一脚本、同一台机器采的）。
> 复现：`python3 tools/bench.py --compare tools/bench_baseline_0.3.0.json`（加 `--strict` 时有不达标即退出码 1）。

原则（照架构 §5）：**先量化再动手**；只做"不改语义"的改动；每项都要有前后数字；拿不到收益就回滚 or 明确记成 no-op。

---

## 一、指标表（baseline 0.3.0 → now 0.4.0）

环境：CPython 3.11.1 / linux（沙箱）/ 离线。**同一台机器、同一次会话内**先后测两棵树。
`now` 列是本文定稿前的那次实测（`--compare` 输出；该机 `import_ms` 单次抖动 ±1.5 ms，
其余指标抖动 ±5%；表后给了多次重测的区间）。

| 指标 | 测法（离线） | baseline | now | 比值 | 阈值 | 判定 |
|---|---|---:|---:|---:|---|---|
| `import_ms` | 5 次子进程 `import tdxdata` 墙钟中位数 | 43.299 | 48.692 | 1.12× | ≤ 0.90× | **未达**（见 §三，no-op + 证据） |
| `parse_us` | 1000 次 `session.parse(<6KB ResultSets>)` 均值 | 93.804 | 59.981 | **0.64×** | ≤ 0.85× | PASS |
| `parse_union_us` | 1000 次 `session.parse(<5 RS 多表>)` 均值 | 16.049 | 10.691 | **0.67×** | ≤ 0.85× | PASS |
| `get_cache_hit_us` | 200 次 `get("lhb")` 命中 `TTLCache` 均值 | 117.910 | 118.196 | 1.00× | ≤ 1000 µs | PASS（绝对值） |
| `build_body_us` | 1000 次 `ctlmap.fill` + `ctlmap.build_body` 均值 | 9.633 | 7.369 | **0.76×** | ≤ 0.90× | PASS |
| `pb_decode_us` | 500 次 `pb.decode+parse_table` 与 `PBSample` 解码均值 | 450.948 | 313.975 | **0.70×** | ≤ 0.90× | PASS |
| `mem_mb` | `tracemalloc` peak（200 次 cache-hit get 后 + `gc.collect()`） | 0.163 | 0.162 | 0.99× | ≤ 1.20× | PASS |

单位：`import_ms` = ms；`parse_us` / `parse_union_us` / `get_cache_hit_us` / `build_body_us` /
`pb_decode_us` = µs；`mem_mb` = MiB。

多次重测的区间（说明不是"挑一次好看的"）：

| 指标 | baseline 区间 | now 区间 |
|---|---|---|
| `import_ms` | 43.3 – 45.5 | 45.0 – 48.7 |
| `parse_us` | 93 – 95 | 59 – 63 |
| `parse_union_us` | 16.0 – 16.2 | 10.7 – 11.0 |
| `get_cache_hit_us` | 117 – 119 | 117 – 123 |
| `build_body_us` | 9.6 – 9.7 | 7.2 – 7.5 |
| `pb_decode_us` | 448 – 452 | 306 – 314 |
| `mem_mb` | 0.162 – 0.165 | 0.158 – 0.165 |

**7 项里 6 项达标**（含 4 项超额）；唯一未达的是 `import_ms`，原因与证据见 §三。

---

## 二、逐项做法（对应架构 §5.2 的 8 条）

### 1. `session.parse()` 单趟化 + 列并集去重（T24）→ `parse_us` 0.64×、`parse_union_us` 0.67×

`tdxdata/_engine/session.py::parse`

* 旧：每张 RS 先 `_filled(rows)` 全表扫一遍（选主表用），选定主表后再
  `rows = [r for r in rows if _filled([r])]` 逐行再扫一遍，列名并集用
  `if n not in union` 的 **list 线性查重**（列多时 O(n²)）。
* 新：**一趟**同时算出「非空单元格总数（主表键）/ 每行是否非空 / 行长 / 列名数」；
  列并集用 `dict` 保序去重（等价 `dict.fromkeys`）；整行空时 `all(nonempty)` 短路，
  常见情况连列表都不用重建。
* 返回值三元组结构**一字不变**（`verdict, n_rows, n_cols, cols, rows, primary`），
  主表键的字典序与 tie-break 与原实现逐位一致。

### 2. `_ask_locked()` 先按 framing 预判再判完整性（T24）

`tdxdata/_engine/session.py::_ask_locked` + 新增 `_maybe_complete()`

* 旧：每收到一个小包就把「已收全部字节」重新 `join → unwrap → json.loads` 一遍
  （压缩包要**全量重解压**）。
* 新：把已收字节增量累加（`buf += b`，不每轮 `join`），先做**廉价预判**：
  * 带 `{"Length": "N"}` 头（数据中心回包的标准形态，压缩/明文都一样）→ `N` 是包体
    字节数，`len(buf) >= 头尾 + N` 才可能收齐；
  * 无头明文 JSON → 末尾出现 `}`/`]` 才可能收齐；
  * 无头二进制（zlib 等）→ **不预判**（恒去真判，语义与改造前完全一致）；
  * 距上次判定累计 ≥ 64 KB → 无条件判一次（安全阀）。
* 预判通过后仍由**原来的** `_complete(unwrap(buf))` 说话 → 不可能"晚判到丢包"；
  `ask` / `ask_blobs` 的返回（含 `keep_blobs=True` 的包边界）逐字节不变
  （`tests/test_transport_arch001.py`、`tests/test_session_offline_b4.py` 守）。
* 这条**没有 bench 指标**（它不在 §5.1 的 7 项里）：收益是"每包不再全量解压重扫"，
  正确性由上面两个测试文件 + 新增的 `_maybe_complete` 4 条单测钉住。

### 3. `datacenter.unwrap()` 快路径（T25）

`tdxdata/_engine/datacenter.py::unwrap` / `_try_zlib`

* 入口 `len(buf) < 8` 直接返回（`{"Length": "N"}` 头最短 16 字节、合法 zlib 帧 ≥ 8 字节）；
* `_try_zlib` 加 **2 字节魔数快判**：zlib 头首字节低 4 位（CM=deflate=8）不对就
  `return None`，不再让"候选偏移试错"走一次 `zlib.error` 异常（Python 里异常比位与判贵两个数量级）。
  该判据**不会误拒**合法流（zlib 的 CM 恒为 8）。
* 微基准（自造"包体前有 8 字节填充、要试到偏移 8 才命中"的缓冲，2000 次均值）：

  | | baseline | now | 比值 |
  |---|---:|---:|---:|
  | `unwrap` 单次 | 10.98 µs | **3.09 µs** | **0.28×** |

  （这条不在 §5.1 的 7 项指标里，故单列微基准；`tests/test_zlib_limits.py` 的
  全包扫描把"无上限解压"红线照旧守着。）

### 4. `_catalog()` / `_templates()` 合并为一次遍历（T25）

`tdxdata/_client/catalog.py::_read_catalog` / `_build_templates` + `tdxdata/client.py`

* 读台账填 `_CATALOG` 时**顺手**建好「命令 → 参数模板」索引（`_read_catalog(..., templates)`），
  `_templates()` 只剩兜底（`_CMD_TEMPLATES` 被单独清空的测试场景）。
* **实测收益 ≈ 0**（冷启动 `_catalog()+_templates()`：0.758 ms → 0.883 ms；但产品数
  502 → 525、+4.6%，折算每个产品 1.51 µs → 1.68 µs，差异在噪声内）。
  原因是旧实现本来也只循环一遍（`_catalog()` 只做 JSON 解析，循环在 `_templates()` 里）。
  按架构 §5.2-4 保留这项（"一次遍历两个用途"，代码更直白），但**不声称它省了时间**。
* 顺带（T25 清洁）：`_client/*` 的 import 头按"这个 mixin 真用到的名字"裁剪
  （9 个文件 −187 行），`import_ms` 无可测变化（模块间 `sys.modules` 命中，代价在噪声内）。
* import 期不读任何目录：`assert tdxdata.client._CATALOG == {}`（`tests/test_client_split.py` 守）。

### 5. `_FetchSpec` 用 `@dataclass(frozen=True, slots=True)`（T26）

`tdxdata/_client/pipeline.py::_FetchSpec`

* **决定：做**。每次 `_fetch()` 都造一个 spec（33 个公开方法共用一条管道），
  `slots=True` 去掉实例 `__dict__`；Python **3.10** 起支持，符合下限红线；
  `frozen` + `slots` 与 `dataclasses.replace` 相容（`tests/test_fetch_contract.py` 绿）。
* **不动** `models.py` 的公开 dataclass（`Table.domain` 这类运行期属性赋值是既有测试依赖，
  加 slots 会炸）—— 与架构 §5.2-5 一致。
* `mem_mb` 0.99×（持平，未变差）：这项收益体现在"每请求少一个 dict 分配"，量级在
  0.16 MiB 的 peak 里看不出来，如实记持平。

### 6. `pb.py` 热点局部绑定（T26）→ `pb_decode_us` 0.70×（450.9 → 314.0 µs）

`tdxdata/_engine/pb.py`

* `read_varint`：单字节 varint 快路径（绝大多数 tag/长度就是 1 字节）+ `len(buf)` 提到循环外；
* 新增 `_text_of()`：**一次解码**就得出"是不是文本 + 文本是什么"
  （旧写法 `_looks_text(raw)` 判完，`decode_message` 又 `raw.decode("utf-8")` 一遍）；
  纯 ASCII 走 C 级 `bytes.translate(None, _TEXT_OK)` 判可打印，非 ASCII 仍走逐字符（语义不变）；
  `_looks_text` 保留为薄壳（旧名可用）。
* `decode_message`：把每轮都要查的名字绑成局部（`read_varint` / `_text_of` / 递归名 / `list.append`）。
* 说明：架构 §5.2-6 提到的 `struct.unpack_from` 局部绑定在 `pb.py` 里**没有对应热点**
  （`pb.decode_message` 不用 struct；用 struct 的 `hq_pb._decode_one_sample` 实测只占
  `pb_decode_us` 的 49 µs/446 µs，按"拿不到收益就不动"保留原样）。

### 7. 缓存命中路径的 `_now()` 复用 —— **no-op**（有测量证据）

`cProfile` 实测 200 次 `get("lhb")` 命中缓存的构成（v0.4 代码，总 0.19 s）：

| 环节 | 累计占比 |
|---|---:|
| `Provenance.__post_init__` / `dataclasses.replace`（`_stamp_table` + `_describe_product` 各造几次） | **74%** |
| `_stamp_table` | 39% |
| `_describe_product` | 42% |
| `_fill`（占位符替换） | 12% |
| **`_now()`** | **3%** |

* 架构 §5.2-7 规定"仅当 bench 显示 `_now()` 占 cache-hit 主要成本（>10%）时做"，
  实测 **3%** → **不做**（改它只会把"判定结果缓存"这个正确性风险请进来）。
* 且 `get_cache_hit_us` 绝对值 118 µs，离阈值 1000 µs 差 8 倍 —— 没有优化压力。
* 未来机会（**本轮不动**）：真正的大头是每次盖 provenance 都要 `dataclasses.replace`
  + 重新跑 `__post_init__` 的校验（`Provenance` 是不可变一等字段，改它属于公开类型契约）。

### 8. `import` 侧 —— **no-op**（`-X importtime` 证据）

`python3 -X importtime -c "import tdxdata"`（本机，多次）：

| | tdxdata 累计 import 时间 | 墙钟 `import_ms`（含解释器启动 ≈ 12–14 ms） |
|---|---:|---:|
| 0.3.0 基线 | 31.6 – 32.4 ms | 43.3 – 45.5 ms |
| 0.4.0 | 32.4 – 34.6 ms | 45.0 – 48.7 ms |

`0.4.0` 自耗时间（self，top 10，一次典型采样）：

| 模块 | self |
|---|---:|
| `tdxdata.models` | 3.30 ms |
| `tdxdata.sections.macro` | 1.78 ms |
| `tdxdata._provenance` | 1.08 ms |
| `tdxdata.enums` | 1.00 ms |
| `tdxdata._client.pipeline` | 0.91 ms |
| `tdxdata.capabilities` | 0.85 ms |
| `tdxdata.series_kinds` | 0.73 ms |
| `tdxdata.timeliness` | 0.59 ms |
| `tdxdata.client` | 0.53 ms |
| `tdxdata.invariants` | 0.52 ms |

**阶段 E 当时的结论：`import_ms` 的 ≤0.90× 目标不达（实测 1.05–1.12×），按架构允许的 no-op 处理**
（阶段 G 复核后已用 PEP 562 懒导出补到达标，见本文件 §五）。当时的依据：

1. 要降 10%（≈ −4.5 ms 墙钟）只能砍 `tdxdata` 自己的 ~33 ms：其中 `models`（3.3 ms）、
   `enums`（1.0 ms）、`series_kinds`（0.7 ms）、`timeliness`（0.6 ms）都是
   `tdxdata.__all__` 里的**公开类型** —— 改成懒加载会让 `from tdxdata import Bar` 语义变脆，
   且 `tests/test_core.py::test_public_exports_complete` / `gate` 第 2/11 条都会触发 import。
2. 架构 §5.2-8 的门槛是"收益 > 15% 的 import 时间才做"：可懒加载的
   `capabilities`（0.85 ms）+ `sections.macro`（1.78 ms）= 2.6 ms ≈ **7.8%**（< 15%），
   且 `macro` 只是从"import 期"挪到"第一次 `Client()`"（用户体感不变）。
3. 拆包本身只加了 ~1.7 ms（10 个模块 vs 1 个模块的 import 机开销，`sys.modules` 命中后
   重复 import 语句已被 T25 裁到"只用到的名字"）；`-X importtime` 里 `_client.*`
   全部加起来 ≈ 2.0 ms，已是拆分的固有成本。

因此 **0.4.0 的 import 侧结论：与 0.3.0 基本持平（±1.7 ms / ±5%），不宣称改善**；
若将来要动，正确做法是"公开类型也懒导出 + 同步改门禁与文档"，那是一独立任务。

---

## 三、红线自查

* `Client(concurrency=…)` 仍 `TypeError`、`AsyncClient(max_concurrency=1)` 默认、
  `pacer.BASE_GAP=2.2` 未动（`tests/test_no_concurrency.py` 绿）；
* 零第三方依赖、Python 3.10 语法（`dataclass(slots=True)` 是 3.10 起的特性）；
* 公开契约不变：`tdxdata.__all__` 54 项、`dir(Client)` 非下划线 51 个
  （`tests/test_client_split.py` 的快照逐个相等）；
* `tests/test_zlib_limits.py`：全包"无上限解压"扫描 0 命中（新加的魔数快判走
  `zliblimit.inflate_limited`，没有新增解压入口）；
* 所有数字都来自 `tools/bench.py` 的真实测量（`--save` 落的 JSON 可复核），
  没有估数；未达标的项目在表里标 **FAIL**，不改成"通过"。

---

## 四、回归门禁（T27）

`tests/test_bench_smoke.py`（6 条，约 1.2 s）：

* fixture 入仓齐全且总量 < 100 KB；
* 基线 JSON 形状对（`schema` / `version=="0.3.0"` / 7 个指标都在）；
* `tools/bench.py --json` 输出**可解析**、7 项指标齐全（带 `unit` / `n`）；
* **宽松上界**（防量级回退，不掐目标值防 CI 抖动）：
  `parse_us` / `parse_union_us` / `build_body_us` / `pb_decode_us` ≤ 1.05× 基线，
  `mem_mb` ≤ 1.20×，`import_ms` ≤ 1.50×（子进程墙钟噪声最大），
  `get_cache_hit_us` ≤ 1000 µs（绝对值）；
* `--strict` 在已达标指标上退出码 0（`--compare` 的语义有测试守）；
* 表格输出同时含 baseline / now 与可解析 JSON。

命令：

```
python3 tools/bench.py --compare tools/bench_baseline_0.3.0.json
python3 tools/bench.py --compare tools/bench_baseline_0.3.0.json --strict   # 不达标则退出码 1
python3 -m pytest tests/test_bench_smoke.py -q -p no:pylama
```

---

## 五、`import_ms` 补救实验（阶段 G，2026-12-23）

### 5.1 诊断（`python3 -X importtime -c "import tdxdata"`）

拆包后（阶段 F 实测 1.09×，43.3 → 47.1 ms 墙钟），`-X importtime` 的 cumulative ≈ 33–34 ms：

| 项 | 耗时（cum） | 说明 |
|---|---|---|
| `tdxdata.client` | **≈ 30.3 ms**（self 仅 0.5 ms） | 几乎全部 import 成本都在这里 |
| ├ `tdxdata.models` | 18.1 ms | 其中 `dataclasses` 8.0（连带 `inspect` 5.6 / `ast` / `re`）、`enum` 2.9、`typing` 1.9、`datetime` 1.7、`json` 1.3、models 自身 3.2 |
| ├ `tdxdata._client.*`（8 个 mixin） | ≈ 2.2 ms | 拆分的固有成本（10 个模块 vs 1 个） |
| ├ `tdxdata.timeliness` / `_provenance` | ≈ 1.6 ms | 时效判定（公开 `NowInfo` 等） |
| ├ `tdxdata.sections.macro` | 1.8 ms | 只有 `Client.macro` 属性用 |
| └ `tdxdata._logging`（stdlib `logging`） | 2.8 ms | 只有 `logger.debug` 发射点用 |

不推迟核心类型的话，可拿的只有 `logging`(2.8) + `macro`(1.8) + 零散的 `typing`/`json`/`datetime`
（被 `models`/`timeliness` 的**运行期**依赖拽住，拿不到）≈ 4.6 ms / 33 ms ≈ **14%** —— 仍 <15% 门槛，
且单个收益都挂在运行期路径上（风险高于收益）。

### 5.2 做法（低风险：PEP 562 懒导出，公开契约不变）

`tdxdata/__init__.py` 把下面三块从「import 期绑定」改成 `__getattr__` 懒导入 ——
与文件里**既有的 `AsyncClient` 懒加载**同一套机制（不是新发明的口子）：

* `Client`、`set_default_date`、`client` 子模块 → `tdxdata.client`；
* `CAPABILITIES` / `INSTRUMENTS` / `Capability` / `by_instrument` / `describe` /
  `capabilities_markdown` → `tdxdata.capabilities`；
* `invariants`、`Violation` → `tdxdata.invariants`。

访问一次后写回模块 `__dict__`，之后是普通属性查找。`tdxdata.__all__` 仍 54 项、
`from tdxdata import Client` / `tdxdata.Client` / `tdxdata.client._fill` 行为全部不变
（守卫：`tests/test_client_split.py::test_lazy_export_client_and_capabilities_still_work`
在子进程里断言「import 期 `tdxdata.client` 不在 `sys.modules`，首次访问后可用」）。

### 5.3 结果（同机重测 3 次）

| 指标 | baseline(0.3.0) | 阶段 F | 本次（阶段 G） | 比值 | 判定 |
|---|---|---|---|---|---|
| `import_ms` | 43.299 | 47.1 | **34.8 – 36.2** | **0.80–0.84×** | PASS（≤0.90×） |

`-X importtime` cumulative：32–34 ms → **≈ 25 ms**（少了 client 的 30 ms，多了懒导出的判断开销）。

### 5.4 诚实标注

这不是「让 import 变快」，而是**把 `tdxdata.client` 的 ~30 ms 从 import 期推迟到首次访问
`tdxdata.Client`**（真正取数的人本来就要付，总成本不变；只有「只用 `tdxdata.__version__`/
`ctlmap`/`models` 这类纯声明式用法」的用户净省）。`import_ms` 指标量的是 `import tdxdata`
单命令的墙钟，因此该指标真实反映了「纯 import 的冷启动成本」下降，但**不能**宣称
「客户端首个请求更快」。若将来要做真正的 import 提速，仍需按 §二 第 1–3 条动
`models`/`dataclasses` 这条根（那是改公开模型表达方式，属独立任务）。
