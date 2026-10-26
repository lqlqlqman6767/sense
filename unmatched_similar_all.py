# -*- coding: utf-8 -*-
"""同院校+省份+专业：所有未匹配 A/B 的备注共同字符串，按 B 去重。"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd

import normalizer as nz

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"
SOURCE = OUT / "匹配结果_江苏_新增关键词.xlsx"

GENERIC = {
    "普通类", "本科", "专科", "公办", "民办", "普通批", "本科批", "提前批",
    "普通本科批", "本科普通批", "物理", "历史", "综合", "不限", "男", "女",
    "只招男生", "只招女生", "色盲", "色弱", "口试", "语种", "学费", "住宿",
    "校本部", "主校区", "校区", "招生", "专业", "计划", "要求", "培养",
    "通过", "参加", "考试", "录取", "考生", "不予", "不予录取", "需参加",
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
        bg[(row["_s"], row["_p"], row["_m"])].append((idx, row))

    all_rows = []
    best_by_b = {}
    kwmeta = defaultdict(lambda: {"pairs": 0, "examples": []})
    groups = 0
    for key, alist in ag.items():
        blist = bg.get(key, [])
        if not blist:
            continue
        groups += 1
        for bi, br in blist:
            best = None
            for ai, ar, at in alist:
                common = sorted(set(at).intersection(br["_t"]), key=lambda x: (-len(x), x))
                if not common:
                    continue
                score = sum(len(x) for x in common)
                row = (score, ai, ar, common)
                if best is None or score > best[0]:
                    best = row
                all_rows.append((ai, ar, bi, br, common, score))
            if best is not None:
                score, ai, ar, common = best
                best_by_b[bi] = {
                    "B_ID": br["b_id"], "B院校": br["院校"], "B省份": br["省份"],
                    "B专业": br["专业名称"], "B备注": br["专业备注"],
                    "最相似A编号": ar["编号"], "A院校": ar["院校名称"],
                    "A生源地": ar["生源地"], "A专业": ar["专业名称"],
                    "A状态": ar["match_status"], "A备注": ar["专业备注"],
                    "共同字符串": " | ".join(common),
                    "相似度": score,
                }

    # 所有 A/B 对中的共同字符串计数
    for ai, ar, bi, br, common, score in all_rows:
        for kw in common:
            st = kwmeta[kw]; st["pairs"] += 1
            if len(st["examples"]) < 2:
                st["examples"].append((ar, br))

    all_rows_out = []
    for ai, ar, bi, br, common, score in all_rows:
        new_kw = [x for x in common if nz.tag_mask(x) == 0]
        all_rows_out.append({
            "A专业备注": ar["专业备注"], "B专业备注": br["专业备注"],
            "A编号": ar["编号"], "B_ID": br["b_id"],
            "A院校": ar["院校名称"], "A生源地": ar["生源地"], "A专业": ar["专业名称"],
            "A状态": ar["match_status"], "B院校": br["院校"], "B省份": br["省份"],
            "B专业": br["专业名称"], "共同字符串": " | ".join(common),
            "建议关键词": " | ".join(new_kw), "相似度": score,
        })

    best_out = sorted(best_by_b.values(), key=lambda r: (-r["相似度"], r["B_ID"]))
    summary = []
    for kw, st in sorted(kwmeta.items(), key=lambda kv: (-kv[1]["pairs"], kv[0])):
        ar, br = st["examples"][0]
        summary.append({
            "关键词": kw, "候选配对数": st["pairs"],
            "示例A": f"{ar['院校名称']} / {ar['专业名称']} / {ar['专业备注']}",
            "示例B": f"{br['院校']} / {br['专业名称']} / {br['专业备注']}",
        })

    stem = "江苏_未匹配_同专业备注相似"
    for name, data, cols in (
        (f"{stem}_配对.csv", all_rows_out, list(all_rows_out[0]) if all_rows_out else ["A专业备注", "B专业备注"]),
        (f"{stem}_B去重.csv", best_out, list(best_out[0]) if best_out else ["B_ID"]),
        (f"{stem}_关键词.csv", summary, list(summary[0]) if summary else ["关键词"]),
    ):
        with (OUT / name).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(data)
    pd.DataFrame(best_out).to_excel(OUT / f"{stem}_B去重.xlsx", index=False)
    print(f"A={len(a)} B={len(b)} groups={groups} all_pairs={len(all_rows_out)} B_unique={len(best_out)} kw={len(summary)}")
    for r in summary[:60]:
        print(r["候选配对数"], r["关键词"])


if __name__ == "__main__":
    main()
