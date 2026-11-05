# -*- coding: utf-8 -*-
"""阶段 0：运行 pytest 并把 before 的失败逐条分类。"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd

BASE = Path(__file__).resolve().parent.parent
DEFAULT_BEFORE = BASE / ".testtmp" / "junit_before.xml"
DEFAULT_AFTER = BASE / ".testtmp" / "junit_after.xml"
DEFAULT_OUT = BASE / "output" / "_testtmp" / "失败测试分类清单_S0.csv"


def _cases(path):
    tree = ET.parse(path)
    root = tree.getroot()
    out = {}
    for tc in root.iter("testcase"):
        name = f"{tc.get('classname', '')}::{tc.get('name', '')}"
        problem = None
        kind = ""
        for child in tc:
            if child.tag in ("failure", "error"):
                problem = child.get("message") or (child.text or "").strip().splitlines()[0]
                kind = child.tag
                break
        out[name] = {"problem": problem, "kind": kind}
    return out


def run(tag, out):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider",
           f"--junitxml={out}"]
    print("RUN", " ".join(cmd))
    return subprocess.call(cmd, cwd=BASE)


def _classify(case, problem, after_ok):
    text = f"{case} {problem or ''}"
    if "\\x00" in text or "x00" in text:
        return "代码回归", "vec_map 对 NUL 字符的截尾缺陷，见设计 E1", "保持失败并上报"
    if after_ok:
        return "测试过时", "补列/夹具修复后通过", "改测试"
    if "plan_type" in text or "special_name" in text or "batch_type" in text:
        return "测试过时", "旧字段名/缺列，见设计 E1", "改测试夹具"
    if "Buffer has wrong number of dimensions" in text:
        return "测试过时", "make_b_table 重复“层次”列，见设计 E1", "改夹具"
    if "len(set(B_COLUMNS.values()))" in text or "assert 14 == 15" in text:
        return "测试过时", "B_COLUMNS 键/列数不同，见设计 E1", "改期望"
    if "HARD_CONFLICT" in text:
        return "测试过时", "HARD_CONFLICT 已是 subject/major_group 硬冲突", "改期望"
    if "特殊类型招生" in text or "普通批" in text or "a_batch_unmapped" in text:
        return "测试过时", "批次别名/批次链行为已变更", "改期望或留待阶段2"
    if "split_major_name" in text:
        return "测试过时", "专业名称片段断言随实现变化", "逐例核对后改测试"
    return "代码回归", "依据不足，按设计 Req 1.9 先不判定为测试过时", "保持失败并上报"


def merge(before, after, out):
    b = _cases(before)
    a = _cases(after)
    rows = []
    for case, item in b.items():
        if item["kind"] not in ("failure", "error"):
            continue
        after_ok = case not in a or a[case]["kind"] not in ("failure", "error")
        conclusion, basis, action = _classify(case, item["problem"], after_ok)
        rows.append({
            "用例标识": case,
            "失败原因": f'{item["kind"]}: {item["problem"] or ""}',
            "补列后结果": "通过" if after_ok else f'仍失败: {a.get(case, {}).get("problem", "")}',
            "分类结论": conclusion,
            "判定依据": basis,
            "处理": action,
        })
    rows.sort(key=lambda r: r["用例标识"])
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["用例标识", "失败原因", "补列后结果", "分类结论", "判定依据", "处理"]).to_csv(
        out, index=False, encoding="utf-8-sig", lineterminator="\n")
    n_before = sum(1 for x in b.values() if x["kind"] in ("failure", "error"))
    assert len(rows) == n_before, (len(rows), n_before)
    print(f"清单 {len(rows)} 行 -> {out}")
    print("代码回归", sum(1 for r in rows if r["分类结论"] == "代码回归"))
    print("测试过时", sum(1 for r in rows if r["分类结论"] == "测试过时"))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--tag", required=True)
    r.add_argument("--out", required=True)
    m = sub.add_parser("merge")
    m.add_argument("--before", default=str(DEFAULT_BEFORE))
    m.add_argument("--after", default=str(DEFAULT_AFTER))
    m.add_argument("--out", default=str(DEFAULT_OUT))
    args = p.parse_args(argv)
    if args.cmd == "run":
        return run(args.tag, args.out)
    merge(args.before, args.after, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
