# -*- coding: utf-8 -*-
"""catalog 跨分支**键级合并**工具（v0.4 阶段 A / T02，一次性化 + 可复用）。

它解决什么问题
--------------
`tdxdata/_engine/catalog/` 下的 json 是「**实测事实源**」：一个研究分支上解出来的
`ctl` / `form` / `note` / `args` 是几十次真机实验的结论，合并分支时手抄必丢。
但两个分支的这些文件**格式还不一样**（main 用 `indent=1`、unlock 用 `indent=2`），
`git merge` 要么整文件冲突、要么（当 main 是 unlock 祖先时）静默取一侧。
所以合并规则必须**机械、可复算、可校验**，这就是本脚本存在的理由。

合并规则（与 `docs/arch-productization-v0.4.md` §2.2 对应）
-----------------------------------------------------------
1. **记录级并集**：同一张表里，`键 → 记录` 做键级并集。
2. **unlock（theirs）覆盖同键**：两条分支都有同一个键时，取 unlock 的**整条记录**
   （不保留 main 的字段）——因为 unlock 的 `note` 是对 main 的**勘误/覆写**，
   例如 `HQServ.hq_nlp_outer_live` 在 main 里是 `verified: true`，unlock 实测定性
   DEAD 后删掉了该字段；字段级合并会把它"复活"成第 547 条 verified，与
   `verified == 546` 的口径冲突（见 `--field-merge-diff` 的自检输出）。
   实测该差集只有 1 条命令，脚本会逐条打印出来，便于复核。
3. **元信息块整块取 unlock**：`说明` / `约定` / `未打通` 是**状态快照**不是数据表，
   做并集会把"已经打通"的键又塞回去（`未打通` 就是典型：unlock 已收敛成 2 条）。
4. **落盘规范化**：`json.dump(doc, ensure_ascii=False, indent=1)`（沿用 main 的
   `indent=1`，无尾换行）—— unlock 的 `indent=2` 正是 14546 行纯格式 diff 的来源，
   规范化一次后消失。
5. **键集合自检**：合并结果必须满足 `main ⊆ merged` 且 `unlock ⊆ merged`；
   所有带 `ctl` 的记录 `ctl` 必须是 `int`；所有 `form` 必须落在 `FORMS` 里。

用法
----
    python3 tools/merge_catalog.py                # 合并并落盘（默认 refs: main / unlock/unsolved-20261221）
    python3 tools/merge_catalog.py --check        # 只校验不落盘；不满足不变量 → 退出码 1
    python3 tools/merge_catalog.py --ours main --theirs unlock/unsolved-20261221
    python3 tools/merge_catalog.py --check --print-merge   # 额外打印「本次重算结果」与盘上差异

`--check` 的判据（**不要求与重算结果逐字节相等**，理由见 docstring 末尾）
--------------------------------------------------------------------
① 两条分支的键都出现在盘上文件里（合并后只允许"叠加"，不允许"丢键"）；
② 所有 `ctl` 为 `int`、所有 `form ∈ FORMS`；
③ 盘上文件是**规范化格式**（`json.dumps(..., indent=1)`，无尾换行）。

为什么 `--check` 不判"逐字节等于重算结果"：后续任务（T03）会在合并结果上**补录**
勘误（`pb_specs.json` 补 `kind`/`ctl_verified`、`未打通` 收敛成 1 条），那是**合法的
叠加**，不是合并失败。`--print-merge` 会把差异逐条打印出来供人工复核。
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys

# ── 路径常量（从本文件位置反推仓库根，和 cwd 无关）─────────────────────────
_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("TDXDATA_ROOT") or os.path.dirname(_HERE)
CATALOG_REL = os.path.join("tdxdata", "_engine", "catalog")

DEFAULT_OURS = "main"
DEFAULT_THEIRS = "unlock/unsolved-20261221"

#: `ctl_map.json` 的 `form` 合法取值（`pb_raw` 是 unlock 新增的第 5 个取值）。
FORMS = ("base", "call", "bare", "obj", "pb_raw")

#: 元信息块：**整块取 theirs**，不做并集。`未打通` 是状态快照，并集会把已打通的塞回去。
META_KEYS = ("说明", "约定", "未打通", "口径", "_meta")

#: 参与合并的 4 个文件 → 其中的「记录表」容器键（`None` = 顶层就是记录表）。
MERGE_SPECS = {
    "ctl_map.json": "commands",
    "dead_cmds.json": None,
    "form_measured.json": None,
    "pb_specs.json": None,
}

#: 明确要求两分支**逐字节一致**的边车（历史上没被改动过；不一致就报错让人看）。
FROZEN_FILES = (
    "verified.json",
    "revived_cmds.json",
    "page_cmd_params.json",
    "raw_args.json",
)

#: **有意从合并结果里移除的键**（`键 → 理由`）：两个 ref 里都还在、但盘上**故意删掉**。
#: 合并脚本的默认判据是"两分支的键都必须留在盘上"（只许叠加、不许丢键）；确实要删键
#: 就得在这里**登记理由**——没登记的丢键仍然报红，所以这不是放松校验，是"可复核豁免"。
#:
#: · `dead_cmds.json` / `CWServ.ph_tdxdatacenter_tjcb_sy`：T07b（2026-12-22）——
#:   unlock 实测 20×8 出数并产品化为 `tjcb_sy`，从 dead 名单移入 `verified.json`
#:   （dead 40→39，verified_rows 421→422，`ctlmap.status()` 由 dead 变 verified）。
INTENTIONAL_REMOVALS = {
    "dead_cmds.json": {
        "CWServ.ph_tdxdatacenter_tjcb_sy":
            "T07b：unlock 实测 20×8 出数 → 从 dead 移入 verified.json（40→39）",
    },
}


# ── git 读取 ────────────────────────────────────────────────────────────────
def _candidate_refs(ref: str):
    """ref 的解析顺序：先原样，再远端跟踪 `origin/<ref>`（CI 浅克隆无本地分支）。"""
    if ref.startswith("origin/"):
        return [ref]
    return [ref, "origin/%s" % ref]


def git_show(ref: str, rel_path: str) -> bytes:
    """取 `ref` 上的文件原文（失败抛 `RuntimeError`，不静默返回空）。

    `ref` 解析不到时回退 `origin/<ref>`（如 CI 里只有远端跟踪分支、没有本地
    `main` / `unlock/unsolved-20261221`）；两者都失败才报错并列出尝试过的 ref。
    """
    spec_path = rel_path.replace(os.sep, "/")
    errors = []
    for candidate in _candidate_refs(ref):
        proc = subprocess.run(
            ["git", "show", "%s:%s" % (candidate, spec_path)],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        if proc.returncode == 0:
            return proc.stdout
        errors.append("%s:%s → %s" % (
            candidate, spec_path,
            proc.stderr.decode("utf-8", "replace").strip()))
    raise RuntimeError("git show 失败（已尝试 %s）：%s"
                       % (", ".join(_candidate_refs(ref)), "；".join(errors)))


def load_ref_doc(ref: str, filename: str) -> dict:
    """读 `ref` 上某个 catalog json。"""
    rel = os.path.join(CATALOG_REL, filename)
    return json.loads(git_show(ref, rel).decode("utf-8"))


def local_path(filename: str) -> str:
    """工作区里该 catalog json 的绝对路径。"""
    return os.path.join(ROOT, CATALOG_REL, filename)


def dump_text(doc: dict) -> str:
    """规范化落盘文本：`indent=1`、不转义中文、**无尾换行**（与 main 的既有格式一致）。"""
    return json.dumps(doc, ensure_ascii=False, indent=1)


def read_local_text(filename: str) -> str:
    with open(local_path(filename), encoding="utf-8") as fh:
        return fh.read()


# ── 合并算法 ────────────────────────────────────────────────────────────────
def merge_map(ours: dict, theirs: dict) -> dict:
    """键级并集：**theirs 顺序 + 同键 theirs 整条覆盖 + ours 独有键补在末尾**。

    顺序刻意跟 theirs 走（而不是 ours），这样相对 unlock 侧文件的 diff 只有
    `indent` 规范化 + ours 独有的少量键，复核时一眼能看出增量。
    """
    merged = {k: copy.deepcopy(v) for k, v in (theirs or {}).items()}
    for key, value in (ours or {}).items():
        if key not in merged:
            merged[key] = copy.deepcopy(value)
    return merged


def merge_doc(ours: dict, theirs: dict, container=None) -> dict:
    """合并一个 catalog 文件的顶层文档。

    `container` 是「记录表」在本文件里的容器键（如 `ctl_map.json` 的 `commands`）；
    为 `None` 表示顶层就是记录表。元信息块（`META_KEYS`）整块取 theirs。
    """
    if container is None:
        records = merge_map(
            {k: v for k, v in ours.items() if k not in META_KEYS},
            {k: v for k, v in theirs.items() if k not in META_KEYS},
        )
        # 元信息块（若有一方带）整块取 theirs，顺序排在最前，与既有文件一致。
        out = {}
        for key in META_KEYS:
            if key in theirs:
                out[key] = copy.deepcopy(theirs[key])
            elif key in ours:
                out[key] = copy.deepcopy(ours[key])
        out.update(records)
        return out

    out = {}
    for key, value in theirs.items():
        if key == container:
            continue
        out[key] = copy.deepcopy(value)
    for key, value in ours.items():
        if key == container or key in out:
            continue
        out[key] = copy.deepcopy(value)
    out[container] = merge_map(ours.get(container) or {}, theirs.get(container) or {})
    return out


def field_merge_delta(ours: dict, theirs: dict, container=None):
    """列出「字段级合并」会多保留的字段（自检用，提示记录级覆盖丢了什么）。

    返回 `[(键, 字段名, ours 值)]`。实测应只有 1 条
    （`HQServ.hq_nlp_outer_live` 的 `verified: true`，unlock 已按 DEAD 取消）。
    """
    ours_map = ours if container is None else (ours.get(container) or {})
    theirs_map = theirs if container is None else (theirs.get(container) or {})
    out = []
    for key, rec in (ours_map or {}).items():
        if key in META_KEYS or not isinstance(rec, dict):
            continue
        other = theirs_map.get(key)
        if not isinstance(other, dict):
            continue
        for field, value in rec.items():
            if field not in other:
                out.append((key, field, value))
    return out


# ── 自检 ────────────────────────────────────────────────────────────────────
def _is_int(value) -> bool:
    """严格的 int 判据（`bool` 是 `int` 的子类，必须排掉）。"""
    return isinstance(value, int) and not isinstance(value, bool)


def _record_problems(filename: str, key: str, rec):
    """单条记录的类型判据（每个文件一张表就够，别写泛化到无用的抽象）。"""
    bad = []
    if filename == "ctl_map.json":
        if not isinstance(rec, dict):
            return ["记录不是 dict：%r" % (type(rec).__name__,)]
        if not _is_int(rec.get("ctl")):
            bad.append("ctl 非 int（%s.%s = %r）" % (key, "ctl", rec.get("ctl")))
        if rec.get("form", "base") not in FORMS:
            bad.append("form 不在 %s（%s = %r）" % (list(FORMS), key, rec.get("form")))
    elif filename == "pb_specs.json":
        if not isinstance(rec, dict):
            return ["记录不是 dict：%r" % (type(rec).__name__,)]
        ctl = rec.get("ctl")
        if isinstance(ctl, list):
            if not ctl or not all(_is_int(x) for x in ctl):
                bad.append("ctl 候选不是 int 列表（%s.ctl = %r）" % (key, ctl))
        elif not _is_int(ctl):
            bad.append("ctl 非 int / int 列表（%s.ctl = %r）" % (key, ctl))
        for field in ("ctl_verified",):
            if field in rec and not _is_int(rec[field]):
                bad.append("%s 非 int（%s.%s = %r）" % (field, key, field, rec[field]))
    elif filename == "dead_cmds.json":
        if not isinstance(rec, dict):
            return ["记录不是 dict：%r" % (type(rec).__name__,)]
        if not (rec.get("reason") or rec.get("note")):
            bad.append("缺 reason/note（%s）" % key)
    elif filename == "form_measured.json":
        if rec not in FORMS:
            bad.append("实测形态不在 %s（%s = %r）" % (list(FORMS), key, rec))
    return bad


def check_invariants(filename: str, doc: dict, ours: dict, theirs: dict, container=None):
    """合并结果的硬不变量；返回 `(问题清单, 摘要)`。"""
    problems = []
    ours_map = ours if container is None else (ours.get(container) or {})
    theirs_map = theirs if container is None else (theirs.get(container) or {})
    merged_map = doc if container is None else (doc.get(container) or {})

    def key_view(mapping):
        return {k for k in (mapping or {}) if k not in META_KEYS}

    miss_ours_all = sorted(key_view(ours_map) - key_view(merged_map))
    miss_theirs_all = sorted(key_view(theirs_map) - key_view(merged_map))
    waived = INTENTIONAL_REMOVALS.get(filename, {})
    waived_hit = sorted(set(miss_ours_all) & set(miss_theirs_all) & set(waived))
    miss_ours = [k for k in miss_ours_all if k not in waived]
    miss_theirs = [k for k in miss_theirs_all if k not in waived]
    if miss_ours:
        problems.append("丢键（ours 有、merged 无）%d 条：%s"
                        % (len(miss_ours), ", ".join(miss_ours[:10])))
    if miss_theirs:
        problems.append("丢键（theirs 有、merged 无）%d 条：%s"
                        % (len(miss_theirs), ", ".join(miss_theirs[:10])))

    bad = []
    for key, rec in (merged_map or {}).items():
        if key in META_KEYS:
            continue
        bad += _record_problems(filename, key, rec)
    if bad:
        problems.append("类型/取值不合法 %d 处：%s" % (len(bad), bad[:5]))

    summary = "键 %d 条（ours %d + theirs %d；未丢键）" % (
        len(key_view(merged_map)), len(key_view(ours_map)), len(key_view(theirs_map)))
    if waived_hit:
        summary += "；有意移除（已登记）%d 条：%s" % (
            len(waived_hit), ", ".join("%s ← %s" % (k, waived[k]) for k in waived_hit))
    return problems, summary


def check_frozen(ours_ref: str, theirs_ref: str):
    """两个边车文件两分支必须逐字节相同（本批不该动它们）。"""
    problems = []
    for name in FROZEN_FILES:
        rel = os.path.join(CATALOG_REL, name)
        try:
            a = git_show(ours_ref, rel)
            b = git_show(theirs_ref, rel)
        except RuntimeError as exc:
            problems.append("%s 读取失败：%s" % (name, exc))
            continue
        if a != b:
            problems.append("%s 两分支内容不同（本批按红线 7 不改它，需人工确认）" % name)
    return problems


# ── 落盘 / 校验 ─────────────────────────────────────────────────────────────
def run_merge(ours_ref: str, theirs_ref: str, verbose: bool = True) -> int:
    """合并 4 个文件并写盘；不变量不满足则**不落盘**、返回 1。"""
    staged = {}
    infos = []
    problems = check_frozen(ours_ref, theirs_ref)
    for filename, container in MERGE_SPECS.items():
        ours = load_ref_doc(ours_ref, filename)
        theirs = load_ref_doc(theirs_ref, filename)
        merged = merge_doc(ours, theirs, container)
        issues, _summary = check_invariants(filename, merged, ours, theirs, container)
        problems += ["%s：%s" % (filename, p) for p in issues]
        staged[filename] = merged
        ours_map = ours if container is None else (ours.get(container) or {})
        theirs_map = theirs if container is None else (theirs.get(container) or {})
        merged_map = merged if container is None else (merged.get(container) or {})
        infos.append((filename,
                      len([k for k in merged_map if k not in META_KEYS]),
                      len([k for k in ours_map if k not in META_KEYS]),
                      len([k for k in theirs_map if k not in META_KEYS]),
                      len(set(merged_map) - set(theirs_map)),
                      field_merge_delta(ours, theirs, container)))

    if problems:
        for p in problems:
            print("❌ 合并自检失败：" + p)
        print("结论：不变量不满足，**未落盘**。")
        return 1

    for filename, merged in staged.items():
        with open(local_path(filename), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(dump_text(merged))

    if verbose:
        print("合并完成（ours=%s ← theirs=%s，indent=1 规范化）：" % (ours_ref, theirs_ref))
        for filename, n, n_ours, n_theirs, added, delta in infos:
            print("  %-20s 记录 %4d 条（ours %d + theirs %d，ours 独有 %d）"
                  % (filename, n, n_ours, n_theirs, added))
            for key, field, value in delta:
                print("    · 同键字段以 theirs 为准：%s.%s（ours 值 %r 已按 unlock 勘误覆盖）"
                      % (key, field, value))
        print("✅ 键集合自检通过：ours ⊆ merged 且 theirs ⊆ merged；ctl 全 int；form ∈ %s"
              % (list(FORMS),))
    return 0


def run_check(ours_ref: str, theirs_ref: str, print_merge: bool = False) -> int:
    """`--check`：校验盘上文件（不写盘）。返回 0 = 通过，1 = 不通过。"""
    problems = check_frozen(ours_ref, theirs_ref)
    notes = []
    for filename, container in MERGE_SPECS.items():
        path = local_path(filename)
        if not os.path.exists(path):
            problems.append("%s 不存在：%s" % (filename, path))
            continue
        raw = read_local_text(filename)
        try:
            doc = json.loads(raw)
        except ValueError as exc:
            problems.append("%s 不是合法 JSON：%s" % (filename, exc))
            continue

        ours = load_ref_doc(ours_ref, filename)
        theirs = load_ref_doc(theirs_ref, filename)
        issues, summary = check_invariants(filename, doc, ours, theirs, container)
        problems += ["%s：%s" % (filename, p) for p in issues]

        if raw != dump_text(doc):
            problems.append("%s 不是规范化格式（应为 indent=1、无尾换行）" % filename)

        recomputed = merge_doc(ours, theirs, container)
        merged_map = doc if container is None else (doc.get(container) or {})
        re_map = recomputed if container is None else (recomputed.get(container) or {})
        added = [k for k in merged_map if k not in re_map]
        same = dump_text(doc) == dump_text(recomputed)
        notes.append("%-20s %s；与重算结果%s%s"
                     % (filename, summary, "一致" if same else "有叠加差异",
                        "" if same else "（盘上新增/改动 %d 条：%s）"
                        % (len(added), ", ".join(sorted(added)[:5]) or "仅字段级勘误")))
        if print_merge and not same:
            for key in sorted(added):
                notes.append("    + %s" % key)

    for note in notes:
        print("  " + note)
    if problems:
        for p in problems:
            print("❌ --check 失败：" + p)
        return 1
    print("✅ merge_catalog --check 通过：ours(%s)/theirs(%s) 键全部在盘上；"
          "ctl 全 int；form ∈ %s；格式已规范化（indent=1）" % (ours_ref, theirs_ref, list(FORMS)))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="tdxdata catalog 跨分支键级合并（记录级并集 / theirs 覆盖 / 元信息块整块取 theirs / indent=1）")
    parser.add_argument("--ours", default=DEFAULT_OURS, help="基线 ref（默认 %s）" % DEFAULT_OURS)
    parser.add_argument("--theirs", default=DEFAULT_THEIRS,
                        help="合入 ref（默认 %s）" % DEFAULT_THEIRS)
    parser.add_argument("--check", action="store_true", help="只校验盘上结果，不写盘")
    parser.add_argument("--print-merge", action="store_true",
                        help="配合 --check：打印盘上与重算结果的叠加差异")
    parser.add_argument("--quiet", action="store_true", help="少打印")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:                                    # noqa: BLE001
            pass
    try:
        if args.check:
            return run_check(args.ours, args.theirs, args.print_merge)
        return run_merge(args.ours, args.theirs, verbose=not args.quiet)
    except RuntimeError as exc:
        print("❌ %s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
