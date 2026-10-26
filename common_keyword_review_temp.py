# -*- coding: utf-8 -*-
"""临时表：双方未匹配且有专业备注的共同字符串。"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd

import normalizer as nz

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"
SOURCE = OUT / ".匹配结果.16540.tmp.xlsx"

GENERIC = {
    "普通类", "本科", "专科", "公办", "民办", "普通批", "本科批", "提前批",
    "普通本科批", "本科普通批", "物理", "历史", "综合", "不限", "男", "女",
    "只招男生", "只招女生", "色盲", "色弱", "口试", "语种", "学费", "住宿",
    "校本部", "主校区", "校区", "招生", "专业", "计划", "要求", "培养",
    "通过", "参加", "考试", "录取", "考生", "不予", "不予录取", "需参加",
}
BAD = re.compile(
    r"(元|学费|住宿|校区|色盲|色弱|视力|身高|体重|面试|政审|语种|口试|"
    r"选科要求|计划人数|录取人数|最低分|位次|控制线|男|女|只招|不招|不予)"
)


def text(v):
    return nz.norm_text(v) or ""


def tokens(raw):
    s = text(raw)
    if not s:
        return []
    s = re.sub(r"[()（）\[\]【】]", "|", s)
    out = []
    for part in re.split(r"[|,，、;；/]+", s):
        p = part.strip()
        p = re.sub(r"^(?:选科要求|语种|口试|办学地点|校区|学费|计划人数|招生类型)[:：]?", "", p)
        p = p.strip(" :：")
        if not (3 <= len(p) <= 50):
            continue
        if p in GENERIC or BAD.search(p):
            continue
        out.append(p)
    return list(dict.fromkeys(out))


def main():
    a = pd.read_excel(SOURCE, sheet_name="ASHEET", dtype=object)
    b = pd.read_excel(SOURCE, sheet_name="BSHEET", dtype=object)
    a = a[a["match_status"].isin(["UNMATCH", "REVIEW"]) & a["专业备注"].notna()].copy()
    b = b[b["匹配状态"].eq("未匹配") & b["专业备注"].notna()].copy()

    for df, scol, pcol, mcol in (
        (a, "院校名称", "生源地", "专业名称"),
        (b, "院校", "省份", "专业名称"),
    ):
        df["_s"] = df[scol].map(nz.norm_school)
        df["_p"] = df[pcol].map(nz.norm_province if scol == "院校名称" else nz.norm_province_name)
        df["_m"] = df[mcol].map(nz.split_major_name).map(lambda x: x[0] if x else None)
        df["_r"] = df["专业备注"].map(text)

    ag = defaultdict(list)
    for idx, row in a.iterrows():
        ag[(row["_s"], row["_p"], row["_m"])].append((idx, row))
    bg = defaultdict(list)
    for idx, row in b.iterrows():
        bg[(row["_s"], row["_p"], row["_m"])].append((idx, row))

    groups = pair_count = 0
    kwmeta = defaultdict(lambda: {"pairs": 0, "exact": 0, "examples": []})
    rows = []
    for key, alist in ag.items():
        blist = bg.get(key, [])
        if not blist:
            continue
        groups += 1
        for ai, ar in alist:
            aset = set(tokens(ar["_r"]))
            if not aset:
                continue
            for bi, br in blist:
                common = sorted(aset.intersection(tokens(br["_r"])), key=lambda x: (-len(x), x))
                if not common:
                    continue
                pair_count += 1
                exact = ar["_r"] == br["_r"]
                for kw in common:
                    if nz.tag_mask(kw) != 0:
                        continue
                    st = kwmeta[kw]
                    st["pairs"] += 1
                    st["exact"] += int(exact)
                    if len(st["examples"]) < 2:
                        st["examples"].append((ar, br))
                    rows.append({
                        "关键词": kw, "A编号": ar["编号"], "A院校": ar["院校名称"],
                        "A生源地": ar["生源地"], "A专业": ar["专业名称"],
                        "A备注": ar["专业备注"], "A状态": ar["match_status"],
                        "B_ID": br["b_id"], "B院校": br["院校"], "B省份": br["省份"],
                        "B专业": br["专业名称"], "B备注": br["专业备注"],
                        "A/B备注完全相同": "是" if exact else "否",
                    })

    dedup = {(r["A编号"], r["B_ID"], r["关键词"]): r for r in rows}
    rows = sorted(dedup.values(), key=lambda r: (-kwmeta[r["关键词"]]["pairs"], r["关键词"]))
    summary = []
    for kw, st in sorted(kwmeta.items(), key=lambda kv: (-kv[1]["pairs"], kv[0])):
        ar, br = st["examples"][0]
        summary.append({
            "关键词": kw, "候选配对数": st["pairs"], "完全相同": st["exact"],
            "示例A院校": ar["院校名称"], "示例A专业": ar["专业名称"],
            "示例A备注": ar["专业备注"], "示例B_ID": br["b_id"], "示例B备注": br["专业备注"],
        })

    stem = "未匹配_临时16540_共同备注关键词"
    with (OUT / f"{stem}.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["关键词"])
        w.writeheader(); w.writerows(rows)
    with (OUT / f"{stem}_汇总.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0]) if summary else ["关键词"])
        w.writeheader(); w.writerows(summary)
    print(f"A={len(a)} B={len(b)} groups={groups} pairs={pair_count} keywords={len(summary)}")
    for r in summary[:50]:
        print(r["候选配对数"], r["关键词"], "|", r["示例A院校"], "|", r["示例B备注"])


if __name__ == "__main__":
    main()
