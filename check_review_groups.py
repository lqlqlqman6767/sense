# -*- coding: utf-8 -*-
"""剩余 REVIEW A / 未匹配 B 的同院校同专业组清单。"""
from collections import defaultdict
import pandas as pd
import normalizer as nz

P = "output/匹配结果_福建_冲突不匹配.xlsx"
A = pd.read_excel(P, sheet_name="ASHEET", dtype=object)
B = pd.read_excel(P, sheet_name="BSHEET", dtype=object)
A = A[A["match_status"].eq("REVIEW")].copy()
B = B[B["匹配状态"].eq("未匹配")].copy()
for df, s, p, m in ((A, "院校名称", "生源地", "专业名称"), (B, "院校", "省份", "专业名称")):
    df["_s"] = df[s].map(nz.norm_school)
    df["_p"] = df[p].map(nz.norm_province if s == "院校名称" else nz.norm_province_name)
    df["_m"] = df[m].map(nz.split_major_name).map(lambda x: x[0] if x else None)
ag, bg = defaultdict(list), defaultdict(list)
for _, r in A.iterrows(): ag[(r["_s"], r["_p"], r["_m"])].append(r)
for _, r in B.iterrows(): bg[(r["_s"], r["_p"], r["_m"])].append(r)
rows = []
for key, ars in ag.items():
    brs = bg.get(key, [])
    if not brs: continue
    rows.append({
        "院校": key[0], "省份": key[1], "专业": key[2],
        "A_REVIEW数": len(ars), "B未匹配数": len(brs),
        "A编号": ",".join(str(x["编号"]) for x in ars),
        "A备注": " || ".join(str(x["专业备注"]) for x in ars),
        "B_ID": ",".join(str(x["b_id"]) for x in brs),
        "B备注": " || ".join(str(x["专业备注"]) for x in brs),
    })
df = pd.DataFrame(rows).sort_values(["A_REVIEW数", "B未匹配数"], ascending=False)
df.to_csv("output/福建_剩余REVIEW_同专业组.csv", index=False, encoding="utf-8-sig")
print("groups", len(df), "A", len(A), "B", len(B))
print(df.head(30).to_string(index=False, max_colwidth=50))
