# 发布流程（构建 / 安装 / 校验）

> 适用范围：`tdxdata` 0.4.0 起的发布。全流程**纯标准库、离线可重复**（不需要联网，
> 不需要第三方构建后端之外的任何工具）。版本单一事实源是 `tdxdata/_version.py`。

## 1. 发布前检查（四项全过再打包）

```bash
cd /workspace/tdxdata
python3 -m pytest tests -q -p no:pylama -m "not online"   # 离线全量（0.4.0 参考：1926 passed）
python3 tools/gate.py                                      # 10 条门禁（第 7 条环境 pylama 插件 / 第 8 条真机 SKIP 除外）
python3 tools/check_imports.py                             # 依赖方向体检（0 违规）
python3 tools/bench.py --compare tools/bench_baseline_0.3.0.json   # 性能对照（允许 no-op 项见 docs/PERF.md）
```

## 2. 构建 wheel

主路径（`pip wheel`，`--no-build-isolation` 用环境里已有的 setuptools，不联网）：

```bash
python3 -m pip wheel . --no-deps --no-build-isolation -w dist
```

备选：

```bash
python3 -m build                # 需先 pip install build（会联网拉构建依赖）
python3 setup.py bdist_wheel    # 老式入口，等价（不推荐，仅应急）
```

产物：`dist/tdxdata-0.4.0-py3-none-any.whl`（纯 Python，无编译扩展）。
`dist/` 已在 `.gitignore` 中，**构建产物不入库**。

> ⚠️ **校验完请清理**：`rm -rf dist build *.egg-info`。`build/` 与 `*.egg-info/` 是
> `pip wheel` / `setup.py` 的临时产物；`tests/test_packaging.py` 有一条
> `test_no_build_artifacts_left_in_project` 断言项目树里**不得残留** `build/` / `dist/` /
> `*.egg-info/`（所以跑全量 pytest 前先清，或把 `-w` 指到仓外临时目录）。

wheel 内容约定（`pyproject.toml` 的 `[tool.setuptools.package-data]`）：

- `tdxdata/py.typed`（PEP 561 类型标记，在包内）
- `tdxdata/data/*.json`（`products.json`、`cache-ttl.json`）
- `tdxdata/_engine/catalog/*.json`（9 个目录文件：`ctl_map` / `verified` / `dead_cmds` /
  `form_measured` / `page_cmd_params` / `pb_specs` / `raw_args` / `revived_cmds` /
  `channel_ok`）
- 元数据 `Requires-Dist`：仅 `dev` extra 有依赖；基础依赖为空（纯标准库）。

## 3. 校验已构建的 wheel

```bash
python3 tools/verify_release.py                # 默认取 dist/ 下最新 wheel
```

脚本做的事（临时 venv，离线）：装 `dist/*.whl`（`--no-deps`）→ 断言

1. `tdxdata.__version__ == importlib.metadata.version("tdxdata") == "0.4.0"`；
2. `Requires-Dist` 为空（无运行期第三方依赖）；
3. `import tdxdata` 成功、`tdxdata --help` 返回 0；
4. `products()` 525 条、`pb_products()` 50 条；
5. `ctlmap.status("HQServ.hq_nlp_db") == "verified"`（目录数据随包正确加载）；
6. `py.typed` 在包内、catalog 9 个 json 齐全。

## 4. 打标签与上传（人工步骤，不在自动化里）

```bash
git tag -a v0.4.0 -m "tdxdata 0.4.0"
git push origin refactor/v0.4-productization --tags
python3 -m twine upload dist/tdxdata-0.4.0-py3-none-any.whl   # 需 PyPI 凭据
```

## 5. 注意事项

- 改版本只改 `tdxdata/_version.py`（`pyproject.toml` 用 `dynamic = ["version"]` 读它，
  `tests/test_version.py` 双路对账；不要在 `pyproject.toml` 写死 `version`）。
- README 的生成块（`<!-- BEGIN: ... -->`）来自 `tdxdata/_docgen.py`：**不要手改块内文字**，
  改数据源/注册表后用生成函数重生成；README 行尾必须保持 **CRLF**（`tests/test_readme_drift.py` 守）。
- CHANGELOG 行尾同样 CRLF；新版本段写在文件顶部（`## [x.y.z] — YYYY-MM-DD`）。
- 新增包内数据文件时同步 `[tool.setuptools.package-data]`，否则 wheel 里缺文件
  （`tests/test_packaging.py` 断言 525 个产品与子包导入）。
