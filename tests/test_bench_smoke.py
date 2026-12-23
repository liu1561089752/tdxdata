# -*- coding: utf-8 -*-
"""性能回归门禁（v0.4 T27）：`tools/bench.py` 能跑、指标齐全、**慢得没边就红**。

为什么要一条测试守性能
----------------------
`tools/bench.py` 是个脚本 —— 脚本不会自己跑，于是"某次重构把 `session.parse` 写回
三趟"这种事只能等用户抱怨。这里把 §5.1 的 7 个指标做成**宽松上界**断言：

* 阈值故意比 `docs/PERF.md` 的目标松（目标 `parse_us ≤ 0.85×` 基线，这里只卡
  `≤ 1.05×`）—— CI 机器的抖动、CPU 降频、解释器版本差异都不该让门禁假红；
* 真正要抓的是**量级回退**（比如"多了一趟全表扫描"= 2 倍、"忘了缓存"= 10 倍）；
* `get_cache_hit_us` 是**绝对值**判据（≤ 1000 µs），不跟基线比 —— 它已经比目标快 8 倍。

基线是入仓的 `tools/bench_baseline_0.3.0.json`（在 0.3.0 的 worktree 里用同一脚本采的）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_BENCH = os.path.join(_ROOT, "tools", "bench.py")
_BASELINE = os.path.join(_ROOT, "tools", "bench_baseline_0.3.0.json")
_FIXTURES = os.path.join(_HERE, "fixtures", "perf")

#: §5.1 的 7 个指标（键名 + 单位）。
METRICS = {
    "import_ms": "ms",
    "parse_us": "µs",
    "parse_union_us": "µs",
    "get_cache_hit_us": "µs",
    "build_body_us": "µs",
    "pb_decode_us": "µs",
    "mem_mb": "MB",
}

#: 宽松上界（**防量级回退**，不是掐着目标值卡 CI）。比值 = now / baseline。
MAX_RATIO = {
    "import_ms": 1.50,        # 子进程墙钟，含解释器启动 → 噪声最大，给最宽
    "parse_us": 1.05,
    "parse_union_us": 1.05,
    "build_body_us": 1.05,
    "pb_decode_us": 1.05,
    "mem_mb": 1.20,
}

#: 绝对值判据（µs）。
MAX_ABS = {"get_cache_hit_us": 1000.0}


def _run_bench(*extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, _BENCH, *extra], cwd=_ROOT,
                          capture_output=True, text=True)


_FULL_REPORT: dict | None = None


def _full_report() -> dict:
    """全跑一次 `bench.py --json` 并缓存（同一进程里两条用例共用，省一次全量测量）。"""
    global _FULL_REPORT
    if _FULL_REPORT is None:
        proc = _run_bench("--json")
        assert proc.returncode == 0, proc.stderr[-2000:]
        _FULL_REPORT = json.loads(proc.stdout)
    return _FULL_REPORT


def _load_baseline() -> dict:
    with open(_BASELINE, encoding="utf-8") as f:
        return json.load(f)


def test_perf_fixtures_ship_and_are_small():
    """fixture 必须入仓（bench 与测试共用），且总量 < 100 KB（§5.1）。"""
    names = sorted(os.listdir(_FIXTURES))
    assert names == ["pbextick_hist.bin", "pbsample.bin", "rs_small.json",
                     "rs_union.json"], names
    total = sum(os.path.getsize(os.path.join(_FIXTURES, n)) for n in names)
    assert total < 100 * 1024, total
    # 6KB 级 ResultSets 载荷（§5.1 的 parse_us 就是打它）
    small = os.path.join(_FIXTURES, "rs_small.json")
    assert 5 * 1024 <= os.path.getsize(small) <= 8 * 1024


def test_baseline_json_shape():
    base = _load_baseline()
    assert base["schema"] == 1
    assert base["version"] == "0.3.0", base["version"]
    assert set(base["metrics"]) == set(METRICS), sorted(base["metrics"])


def test_bench_emits_all_metrics_as_parseable_json():
    """7 个指标都在、都带 unit/n，`import_ms` 用 `--only` 省时间之外的全跑一遍。"""
    report = _full_report()
    assert set(report["metrics"]) == set(METRICS), sorted(report["metrics"])
    for key, unit in METRICS.items():
        rec = report["metrics"][key]
        assert rec["unit"] == unit, (key, rec)
        assert rec["n"] >= 5, (key, rec)
        assert rec["value"] > 0, (key, rec)


_CI_SKIP_REASON = (
    "共享 CI runner 有 CPU 抖动/降频，基线是本机采集的；"
    "性能阈值门禁在本机/基准机执行（CI 只跑功能与结构断言）"
)


@pytest.mark.skipif(bool(os.environ.get("CI")), reason=_CI_SKIP_REASON)
def test_bench_metrics_are_within_loose_bounds():
    """宽松上界（见模块文档）：比值超了就是量级回退，值得人看一眼。"""
    report = _full_report()
    base = _load_baseline()["metrics"]
    bad = []
    for key, rec in report["metrics"].items():
        now = rec["value"]
        if key in MAX_ABS:
            if now > MAX_ABS[key]:
                bad.append("%s=%s > %s（绝对值）" % (key, now, MAX_ABS[key]))
            continue
        limit = base[key]["value"] * MAX_RATIO[key]
        if now > limit:
            bad.append("%s=%.3f > %.3f（= %.2f× 基线，上限 %.2f×）"
                       % (key, now, limit, now / base[key]["value"],
                          MAX_RATIO[key]))
    assert not bad, "性能量级回退：\n" + "\n".join(bad)


@pytest.mark.skipif(bool(os.environ.get("CI")), reason=_CI_SKIP_REASON)
def test_bench_strict_passes_on_the_optimised_metrics():
    """`--strict` 的退出码语义：达标 → 0。这里只挑已经达标的几项（import_ms 见 PERF.md
    的 no-op 说明，它不在 strict 样例里）。"""
    proc = _run_bench("--only", "parse_us,pb_decode_us,get_cache_hit_us",
                      "--compare", _BASELINE, "--strict")
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]


def test_bench_table_shows_baseline_and_now():
    proc = _run_bench("--only", "parse_us", "--compare", _BASELINE)
    assert proc.returncode == 0, proc.stderr[-2000:]
    out = proc.stdout
    assert "baseline" in out and "now" in out
    assert "parse_us" in out
    # 同一份输出里同时给了 JSON（可解析）
    json_start = out.index("{")
    assert "metrics" in json.loads(out[json_start:out.rindex("}") + 1])
