# -*- coding: utf-8 -*-
"""从院校名称映射.xlsx 生成 学校旧名 -> 当前名 映射。"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent
SRC = Path(r"C:\Users\kaopuai\Desktop\院校名称映射.xlsx")
OUT = BASE / "school_name_map.json"


def clean(s):
    s = str(s or "").strip()
    s = re.sub(r"\s+", "", s)
    s = s.strip("：:，,。;；")
    return s


def main():
    df = pd.read_excel(SRC, dtype=object)
    mapping = {}
    details = []
    for _, row in df.iterrows():
        current = clean(row.get("学校名称"))
        remark = clean(row.get("备注"))
        if not current or not remark:
            continue
        additions = []

        m = re.search(r"原名[:：](.+)", remark)
        if m:
            old = clean(m.group(1))
            additions.append((old, current, "原名"))

        m = re.search(r"(?:已改名为|现为|已合并至|已并入|已划至|已合并为|主体为)\s*([^，,。;；]+)", remark)
        if m:
            target = clean(m.group(1))
            additions.append((current, target, "现行/合并"))

        m = re.search(r"名称错误[，,]\s*为\s*([^，,。;；]+)", remark)
        if m:
            additions.append((current, clean(m.group(1)), "纠错"))

        m = re.search(r"已与(.+?)合并为(.+)", remark)
        if m:
            additions.append((clean(m.group(1)), clean(m.group(2)), "合并"))
            additions.append((current, clean(m.group(2)), "合并"))

        # “A、B、C合并” 形式
        m = re.search(r"^(.+?)合并(?:$|[，,。])", remark)
        if m and "、" in m.group(1):
            target = current
            for old in m.group(1).split("、"):
                old = clean(re.sub(r"\(撤销\)|（撤销）", "", old))
                if old:
                    additions.append((old, target, "多校合并"))

        for old, target, kind in additions:
            if not old or not target or old == target:
                continue
            mapping[old] = target
            details.append((old, target, kind))

    # 去环并收敛到最终名称
    def resolve(name, seen=None):
        seen = set() if seen is None else seen
        if name in seen:
            return name
        seen.add(name)
        nxt = mapping.get(name)
        return resolve(nxt, seen) if nxt else name

    resolved = {old: resolve(old) for old in mapping}
    resolved = {old: new for old, new in resolved.items() if old != new}
    OUT.write_text(json.dumps(resolved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("rows", len(df), "map", len(resolved))
    for old, new in list(resolved.items())[:40]:
        print(old, "->", new)
    print("last")
    for old, new in list(resolved.items())[-30:]:
        print(old, "->", new)


if __name__ == "__main__":
    main()
