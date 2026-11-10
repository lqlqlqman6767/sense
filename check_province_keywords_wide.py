# -*- coding: utf-8 -*-
"""更宽的未匹配备注共同字符串：允许短字符串出现在长备注中。"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd

import normalizer as nz

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"
SOURCES = {
    "江西": OUT / "匹配结果_江西.xlsx",
}

GENERIC = {
    "普通类", "本科", "专科", "公办", "民办", "普通批", "本科批", "提前批",
    "普通本科批", "本科普通批", "物理", "历史", "综合", "不限", "男", "女",
    "只招男生", "只招女生", "色盲", "色弱", "口试", "语种", "学费", "住宿",
    "校本部", "主校区", "校区", "招生", "专业", "计划", "要求", "培养",
    "通过", "参加", "考试", "录取", "考生", "不予", "不予录取", "需参加",
}
BAD = re.compile(r"(元|学费|住宿|色盲|色弱|视力|身高|体重|面试|政审|语种|口试|选科要求|计划人数|录取人数|最低分|位次|控制线)")


def txt(v):
    return nz.norm_text(v) or ""


def tokens(raw):
    s = txt(raw)
    if not s:
        return []
    s = re.sub(r"[()（）\[\]【】]", "|", s)
    out = []
    for part in re.split(r"[|,，、;；/]+", s):
        p = part.strip()
        p = re.sub(r"^(?:选科要求|语种|口试|办学地点|校区|学费|计划人数|招生类型)[:：]?", "", p)
        p = p.strip(" :：")
        if not (2 <= len(p) <= 80):
            continue
        if p in GENERIC or BAD.search(p):
            continue
        out.append(p)
    return list(dict.fromkeys(out))


def common_strings(a_text, b_text):
    """短字符串出现在另一侧长文本中即算共同，不要求分词完全相等。"""
    at, bt = tokens(a_text), tokens(b_text)
    common = set()
    for t in bt:
        if t in a_text:
            common.add(t)
    for t in at:
        if t in b_text:
            common.add(t)
    return sorted(common, key=lambda x: (-len(x), x))


def run(province, path):
    a = pd.read_excel(path, sheet_name="ASHEET", dtype=object)
    b = pd.read_excel(path, sheet_name="BSHEET", dtype=object)
    a = a[a["match_status"].isin(["UNMATCH", "REVIEW"])].copy()
    b = b[b["匹配状态"].eq("未匹配")].copy()
    for df, scol, pcol, mcol in (
        (a, "院校名称", "生源地", "专业名称"),
        (b, "院校", "省份", "专业名称"),
    ):
        df["_s"] = df[scol].map(nz.norm_school)
        df["_p"] = df[pcol].map(nz.norm_province if scol == "院校名称" else nz.norm_province_name)
        df["_m"] = df[mcol].map(nz.split_major_name).map(lambda x: x[0] if x else None)
        # A/B 备注字段合并
        if scol == "院校名称":
            df["_r"] = (df["专业备注"].map(txt) + " " + df["专业组备注"].map(txt)).str.strip()
        else:
            df["_r"] = (df["专业备注"].map(txt) + " " + df.get("专业组", pd.Series([""]*len(df))).map(txt)
                         + " " + df.get("专业组名称", pd.Series([""]*len(df))).map(txt)
                         + " " + df.get("招生类型", pd.Series([""]*len(df))).map(txt)).str.strip()

    ag, bg = defaultdict(list), defaultdict(list)
    for idx, row in a.iterrows():
        ag[(row["_s"], row["_p"], row["_m"])].append((idx, row))
    for idx, row in b.iterrows():
        bg[(row["_s"], row["_p"], row["_m"])].append((idx, row))

    kwmeta = defaultdict(lambda: {"pairs": 0, "examples": []})
    all_pairs = []
    for key, alist in ag.items():
        blist = bg.get(key, [])
        if not blist:
            continue
        for ai, ar in alist:
            for bi, br in blist:
                common = common_strings(ar["_r"], br["_r"])
                if not common:
                    continue
                all_pairs.append((ar, br, common))
                for kw in common:
                    if nz.tag_mask(kw) != 0:
                        continue
                    st = kwmeta[kw]
                    st["pairs"] += 1
                    if len(st["examples"]) < 2:
                        st["examples"].append((ar, br))

    summary = []
    for kw, st in sorted(kwmeta.items(), key=lambda kv: (-kv[1]["pairs"], kv[0])):
        ar, br = st["examples"][0]
        summary.append({
            "关键词": kw, "候选配对数": st["pairs"],
            "示例A": f"{ar['院校名称']} / {ar['专业名称']} / {ar['_r']}",
            "示例B": f"{br['院校']} / {br['专业名称']} / {br['_r']}",
        })

    with (OUT / f"{province}_未匹配_宽口径关键词_汇总.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0]) if summary else ["关键词"])
        w.writeheader(); w.writerows(summary)
    print(f"\n=== {province} === A={len(a)} B={len(b)} pairs={len(all_pairs)} keywords={len(summary)}")
    for r in summary[:80]:
        print(r["候选配对数"], r["关键词"])


if __name__ == "__main__":
    for p, f in SOURCES.items():
        run(p, f)
