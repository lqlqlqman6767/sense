# -*- coding: utf-8 -*-
"""阶段 1 计划词典一次性修补工具（默认只预览，--apply 才写）。"""
from __future__ import annotations

import argparse
import hashlib
import shutil
from pathlib import Path

import openpyxl
import pandas as pd

BASE = Path(__file__).resolve().parent.parent
SRC = BASE / "data" / "Detail-sort.xlsx"
BACKUP = BASE / "data" / "Detail-sort.before-stage1.xlsx"


def _split(raw):
    raw = "" if raw is None else str(raw)
    return [x.strip() for x in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n") for x in x.split("/") if x.strip()]


def plan():
    df = pd.read_excel(SRC, dtype=object, keep_default_na=False)
    changes = []
    keep = []
    for _, r in df.iterrows():
        prov, tag = str(r["省份"]).strip(), str(r["细分标签"]).strip()
        raw = str(r["提取字段"]).strip()
        aliases = _split(raw)
        if prov in {"山东", "浙江"} and tag in {"一段", "二段"}:
            changes.append((prov, tag, raw, "<删除行>"))
            continue
        new_aliases = [a for a in aliases if a != "国际班"]
        if prov == "新疆":
            new_aliases = [a for a in new_aliases if "xxx" not in a.lower()]
        if prov == "天津" and tag == "地方专项":
            if "提前本科批B阶段" not in new_aliases:
                new_aliases.append("提前本科批B阶段")
        new_raw = "/".join(dict.fromkeys(new_aliases)) if new_aliases else ""
        if new_raw != raw:
            changes.append((prov, tag, raw, new_raw))
        keep.append({"省份": prov, "细分标签": tag, "提取字段": new_raw, "备注": r.get("备注")})
    return changes, keep


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--apply", action="store_true")
    args = p.parse_args(argv)
    changes, keep = plan()
    print("| 省份 | 细分标签 | 原值 | 新值 |")
    print("|---|---|---|---|")
    for c in changes:
        print("| " + " | ".join(str(x) for x in c) + " |")
    if not args.apply:
        print("dry-run，没有写文件")
        return 0
    if not BACKUP.exists():
        shutil.copyfile(SRC, BACKUP)
        assert hashlib.sha256(SRC.read_bytes()).digest() == hashlib.sha256(BACKUP.read_bytes()).digest()
    wb = openpyxl.Workbook()
    ws = wb.active
    headers = ["省份", "细分标签", "提取字段", "备注"]
    ws.append(headers)
    for r in keep:
        ws.append([r[h] for h in headers])
    wb.save(SRC)
    print(f"已写入 {SRC}，备份 {BACKUP}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
