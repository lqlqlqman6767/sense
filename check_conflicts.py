# -*- coding: utf-8 -*-
"""核查最新输出中已匹配但批次/科类/专业组仍冲突的记录。"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import pandas as pd

import normalizer as nz

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"
SOURCE = OUT / "匹配结果_福建_冲突不匹配.xlsx"


def txt(v):
    return nz.norm_text(v) or ""


def early(v):
    s = txt(v)
    return "提前" in s


def main():
    a = pd.read_excel(SOURCE, sheet_name="ASHEET", dtype=object)
    b = pd.read_excel(SOURCE, sheet_name="BSHEET", dtype=object)
    amap = {str(x): r for x, r in zip(a["编号"], a.to_dict("records"))}
    bm = b[b["匹配状态"].eq("已匹配") & b["关联e_id"].notna()].copy()

    rows = []
    for _, br in bm.iterrows():
        aid = str(br["关联e_id"])
        ar = amap.get(aid)
        if ar is None:
            continue
        asub, bsub = txt(ar["科类"]), txt(br["科类"])
        subject_conflict = bool(asub and bsub and asub != bsub)
        abatch, bbatch = txt(ar["批次"]), txt(br["批次"])
        batch_conflict = bool(abatch and bbatch and early(abatch) != early(bbatch))
        ag = nz.norm_major_group(ar.get("专业组代码"))
        bg = nz.norm_major_group(br.get("专业组代码"))
        if not bg:
            bg = nz.group_from_name(br.get("专业组名称") or br.get("专业组"))
        group_conflict = bool(ag and bg and ag != bg)
        if not (subject_conflict or batch_conflict or group_conflict):
            continue
        rows.append({
            "A编号": aid, "B_ID": br["b_id"],
            "A院校": ar["院校名称"], "B院校": br["院校"],
            "A专业": ar["专业名称"], "B专业": br["专业名称"],
            "A科类": asub, "B科类": bsub, "科类冲突": "是" if subject_conflict else "",
            "A批次": abatch, "B批次": bbatch, "批次冲突": "是" if batch_conflict else "",
            "A组": ag, "B组": bg, "专业组冲突": "是" if group_conflict else "",
            "A备注": ar["专业备注"], "B备注": br["专业备注"],
            "A状态": ar["match_status"], "B状态": br["匹配状态"],
        })

    cols = list(rows[0]) if rows else ["A编号"]
    with (OUT / "福建_异常冲突匹配检查.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)

    # REVIEW 组：同院校+省份+专业名称，剩余 A/B 数量统计
    rev = a[a["match_status"].eq("REVIEW")]
    b_un = b[b["匹配状态"].eq("未匹配")]
    print("异常匹配", len(rows), "A_REVIEW", len(rev), "B未匹配", len(b_un))
    if rows:
        print(pd.DataFrame(rows).head(20).to_string(index=False, max_colwidth=50))
    for label, df, scol, pcol in (("A", rev, "院校名称", "生源地"), ("B", b_un, "院校", "省份")):
        print(label, "行数", len(df))


if __name__ == "__main__":
    main()
