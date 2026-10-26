# -*- coding: utf-8 -*-
"""未匹配 A/B：同院校+省份+专业，按共同备注字符串做一一配对审查。"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd

import normalizer as nz

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"
SOURCE = OUT / "匹配结果.xlsx"

GENERIC = {
    "普通类", "本科", "专科", "公办", "民办", "普通批", "本科批", "提前批",
    "普通本科批", "本科普通批", "物理", "历史", "综合", "不限", "男", "女",
    "只招男生", "只招女生", "色盲", "色弱", "口试", "语种", "学费", "住宿",
    "校本部", "主校区", "校区", "招生", "专业", "计划", "要求", "培养",
    "通过", "参加", "考试", "录取", "考生", "不予", "不予录取", "需参加",
    "定向", "面向", "地区",
}
BAD = re.compile(r"(元|学费|住宿|色盲|色弱|视力|身高|体重|面试|政审|语种|口试|选科要求|计划人数|录取人数|最低分|位次|控制线)")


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
        if not (2 <= len(p) <= 80):
            continue
        if p in GENERIC or BAD.search(p):
            continue
        out.append(p)
    return list(dict.fromkeys(out))


def pair_group(alist, blist):
    """组内按共同字符串总长度一一配对，B 不重复。"""
    candidates = []
    for ai, ar, at in alist:
        aset = set(at)
        if not aset:
            continue
        for bi, br, bt in blist:
            common = sorted(aset.intersection(bt), key=lambda x: (-len(x), x))
            if not common:
                continue
            score = sum(len(x) for x in common)
            # 定向/地区/班型类字符串优先
            bonus = sum(3 for x in common if re.search(r"(定向|面向|地区|州|县|市|区|班|项目|方向)", x))
            candidates.append({
                "ai": ai, "bi": bi, "score": score + bonus,
                "common": common[:6],
            })
    # 高分优先，A/B 都只能出现一次
    used_a, used_b, pairs = set(), set(), []
    for c in sorted(candidates, key=lambda x: (-x["score"], x["ai"], x["bi"])):
        if c["ai"] in used_a or c["bi"] in used_b:
            continue
        used_a.add(c["ai"])
        used_b.add(c["bi"])
        pairs.append(c)
    return pairs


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
        df["_t"] = df["专业备注"].map(tokens)

    ag = defaultdict(list)
    for idx, row in a.iterrows():
        ag[(row["_s"], row["_p"], row["_m"])].append((idx, row, row["_t"]))
    bg = defaultdict(list)
    for idx, row in b.iterrows():
        bg[(row["_s"], row["_p"], row["_m"])].append((idx, row, row["_t"]))

    rows = []
    kwmeta = defaultdict(lambda: {"pairs": 0, "examples": []})
    groups = 0
    for key, alist in ag.items():
        blist = bg.get(key, [])
        if not blist:
            continue
        groups += 1
        for p in pair_group(alist, blist):
            ar = a.loc[p["ai"]]
            br = b.loc[p["bi"]]
            common = p["common"]
            new_kw = [x for x in common if nz.tag_mask(x) == 0]
            for kw in new_kw:
                st = kwmeta[kw]
                st["pairs"] += 1
                if len(st["examples"]) < 2:
                    st["examples"].append((ar, br))
            rows.append({
                "A专业备注": ar["专业备注"],
                "B专业备注": br["专业备注"],
                "A编号": ar["编号"],
                "B_ID": br["b_id"],
                "A院校": ar["院校名称"],
                "A生源地": ar["生源地"],
                "A专业": ar["专业名称"],
                "A状态": ar["match_status"],
                "B院校": br["院校"],
                "B省份": br["省份"],
                "B专业": br["专业名称"],
                "共同字符串": " | ".join(common),
                "建议关键词": " | ".join(new_kw),
                "配对分": p["score"],
            })

    rows.sort(key=lambda r: (-r["配对分"], r["A编号"], r["B_ID"]))
    summary = []
    for kw, st in sorted(kwmeta.items(), key=lambda kv: (-kv[1]["pairs"], kv[0])):
        ar, br = st["examples"][0]
        summary.append({
            "关键词": kw, "候选配对数": st["pairs"],
            "示例A": f"{ar['院校名称']} / {ar['专业名称']} / {ar['专业备注']}",
            "示例B": f"{br['院校']} / {br['专业名称']} / {br['专业备注']}",
        })

    stem = "未匹配_同专业共同备注_配对"
    with (OUT / f"{stem}.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["A专业备注", "B专业备注"])
        w.writeheader(); w.writerows(rows)
    with (OUT / f"{stem}_关键词.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0]) if summary else ["关键词"])
        w.writeheader(); w.writerows(summary)

    # 用户要求两列：A专业备注 / B专业备注；同时保留编号便于核查
    if rows:
        pair_df = pd.DataFrame(rows)
        pair_df.to_excel(OUT / f"{stem}.xlsx", index=False)
    print(f"A={len(a)} B={len(b)} groups={groups} pairs={len(rows)} keywords={len(summary)}")
    for r in summary[:40]:
        print(r["候选配对数"], r["关键词"])


if __name__ == "__main__":
    main()
