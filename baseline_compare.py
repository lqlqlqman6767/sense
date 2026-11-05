# -*- coding: utf-8 -*-
"""冻结改前基线，并对比两个匹配结果工作簿。

用法：
  python baseline_compare.py freeze
  python baseline_compare.py verify
  python baseline_compare.py compare --before ... --after ... --province 陕西 --stage 0 --kind baseline
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import sys
from pathlib import Path

import pandas as pd

import config

BASELINE_NAMES = ("匹配结果_辽宁.xlsx", "匹配结果_陕西.xlsx")


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _summary_path() -> Path:
    return config.BASELINE_DIR / "baseline_sha256.json"


def freeze(sources=None):
    config.BASELINE_DIR.mkdir(parents=True, exist_ok=True)
    sources = [Path(p) for p in (sources or [config.BASE_DIR / "output" / n for n in BASELINE_NAMES])]
    names = [p.name for p in sources]
    summary = _summary_path()
    existing = [config.BASELINE_DIR / n for n in names]
    if summary.exists() or any(p.exists() for p in existing):
        raise SystemExit("基线已存在，拒绝覆盖；请先人工确认")
    for src in sources:
        if not src.is_file():
            raise SystemExit(f"源文件不存在：{src}")
        shutil.copyfile(src, config.BASELINE_DIR / src.name)
    files = []
    for name in names:
        p = config.BASELINE_DIR / name
        files.append({"name": name, "sha256": _sha(p), "bytes": p.stat().st_size})
        os.chmod(p, stat.S_IREAD)
    summary.write_text(json.dumps({"version": 1, "files": files}, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    print(f"基线已冻结：{config.BASELINE_DIR}，{len(files)} 个文件")


def verify():
    summary = _summary_path()
    if not summary.exists():
        raise SystemExit("缺少 baseline_sha256.json")
    data = json.loads(summary.read_text(encoding="utf-8"))
    bad = []
    for item in data.get("files", []):
        p = config.BASELINE_DIR / item["name"]
        if not p.exists() or _sha(p) != item["sha256"]:
            bad.append(item["name"])
    if bad:
        raise SystemExit("基线摘要不一致：" + ", ".join(bad))
    print("基线摘要一致")


def _read(path: Path):
    if not path.is_file():
        raise SystemExit(f"文件不存在：{path}")
    x = pd.ExcelFile(path, engine="openpyxl")
    need = {"ASHEET", "BSHEET", "匹配表"}
    if not need.issubset(set(x.sheet_names)):
        raise SystemExit(f"{path} 缺少工作表：{sorted(need - set(x.sheet_names))}")
    a = pd.read_excel(path, sheet_name="ASHEET", dtype=object, keep_default_na=False)
    b = pd.read_excel(path, sheet_name="BSHEET", dtype=object, keep_default_na=False)
    m = pd.read_excel(path, sheet_name="匹配表", dtype=object, keep_default_na=False)
    for col in ("编号", "match_status", "reason_desc", "match_rule"):
        if col not in a.columns:
            raise SystemExit(f"{path} ASHEET 缺少列：{col}")
    for col in ("b_id", "关联e_id", "匹配状态"):
        if col not in b.columns and col != "b_id":
            raise SystemExit(f"{path} BSHEET 缺少列：{col}")
    # 辽宁改前基线没有 b_id；允许只比状态/原因码/规则，不伪造 B_ID。
    has_bid = "b_id" in b.columns
    if "关联e_id" not in b.columns or "匹配状态" not in b.columns:
        raise SystemExit(f"{path} BSHEET 缺少关联e_id/匹配状态")
    if a["编号"].astype(str).duplicated().any():
        raise SystemExit(f"{path} ASHEET 存在重复编号")
    return a, b, has_bid


def _reason(desc):
    text = str(desc or "")
    for code, label in config.REASON_CODES.items():
        if text.startswith(label):
            return code
    return ""


def _rows(path: Path):
    a, b, has_bid = _read(path)
    bmap = {}
    for _, r in b.iterrows():
        if str(r.get("匹配状态")) == "已匹配" and str(r.get("关联e_id", "")) != "":
            bmap[str(r["关联e_id"])] = str(r.get("b_id", "")) if has_bid else ""
    out = {}
    for _, r in a.iterrows():
        num = str(r.get("编号", ""))
        out[num] = {
            "status": str(r.get("match_status", "")),
            "code": _reason(r.get("reason_desc", "")),
            "rule": str(r.get("match_rule", "")),
            "bid": bmap.get(num, ""),
        }
    return out, has_bid


def compare(before: Path, after: Path, province: str, stage: int, kind: str, out_dir: Path):
    before = Path(before)
    after = Path(after)
    old, old_bid = _rows(before)
    new, new_bid = _rows(after)
    bid_enabled = old_bid and new_bid
    if not bid_enabled:
        for v in old.values():
            v["bid"] = ""
        for v in new.values():
            v["bid"] = ""
        print("[警告] 基线缺少 b_id，B_ID 不参与变化判定")

    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = out_dir / f"S{stage}_{province}_{kind}"

    # 计数表
    counts = []
    def add(cat, val, x, y):
        counts.append({"统计类别": cat, "取值": val, "改前值": x, "改后值": y, "差值": y - x})
    for s in ("MATCH", "REVIEW", "UNMATCH"):
        add("状态", s, sum(1 for v in old.values() if v["status"] == s),
            sum(1 for v in new.values() if v["status"] == s))
    for code in config.REASON_CODES:
        add("原因码", code, sum(1 for v in old.values() if v["code"] == code),
            sum(1 for v in new.values() if v["code"] == code))
    rules = sorted({v["rule"] for v in old.values() if v["rule"]} |
                   {v["rule"] for v in new.values() if v["rule"]})
    for rule in rules:
        add("规则编号", rule, sum(1 for v in old.values() if v["rule"] == rule),
            sum(1 for v in new.values() if v["rule"] == rule))
    add("规则编号", "无规则编号", sum(1 for v in old.values() if not v["rule"]),
        sum(1 for v in new.values() if not v["rule"]))
    pd.DataFrame(counts, columns=["统计类别", "取值", "改前值", "改后值", "差值"]).to_csv(
        f"{prefix}_计数表.csv", index=False, encoding="utf-8-sig", lineterminator="\n")

    # 变化清单
    rows = []
    common = sorted(set(old) & set(new))
    for num in common:
        o, n = old[num], new[num]
        if (o["status"], o["code"], o["bid"], o["rule"]) == (n["status"], n["code"], n["bid"], n["rule"]):
            continue
        rows.append({
            "编号": num,
            "改前状态": o["status"], "改前原因码": o["code"], "改前B_ID": o["bid"], "改前规则编号": o["rule"],
            "改后状态": n["status"], "改后原因码": n["code"], "改后B_ID": n["bid"], "改后规则编号": n["rule"],
            "变化类别": f'{o["status"]}→{n["status"]}',
        })
    cols = ["编号", "改前状态", "改前原因码", "改前B_ID", "改前规则编号",
            "改后状态", "改后原因码", "改后B_ID", "改后规则编号", "变化类别"]
    pd.DataFrame(rows, columns=cols).sort_values("编号", kind="mergesort").to_csv(
        f"{prefix}_变化清单.csv", index=False, encoding="utf-8-sig", lineterminator="\n")

    # 单侧编号
    left = sorted(set(old) - set(new))
    right = sorted(set(new) - set(old))
    if left or right:
        pd.DataFrame([{"编号": n, "所在侧": "仅改前"} for n in left] +
                     [{"编号": n, "所在侧": "仅改后"} for n in right]).to_csv(
            f"{prefix}_单侧编号.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
    print(f"对比完成：{prefix}_计数表.csv；变化 {len(rows)} 条；仅前 {len(left)}；仅后 {len(right)}")


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--src", action="append")
    sub.add_parser("verify")
    c = sub.add_parser("compare")
    c.add_argument("--before", required=True)
    c.add_argument("--after", required=True)
    c.add_argument("--province", required=True)
    c.add_argument("--stage", type=int, required=True)
    c.add_argument("--kind", choices=("baseline", "prev"), required=True)
    c.add_argument("--out-dir", default=str(config.BASE_DIR / "output" / "_compare"))
    args = p.parse_args(argv)
    if args.cmd == "freeze":
        freeze(args.src)
    elif args.cmd == "verify":
        verify()
    else:
        compare(Path(args.before), Path(args.after), args.province, args.stage, args.kind, Path(args.out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
