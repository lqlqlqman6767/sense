# -*- coding: utf-8 -*-
"""检查已匹配记录中 A/B “面向XX/定向XX” 地区是否互相冲突。"""
import re
import pandas as pd

P = "output/匹配结果_福建_冲突不匹配.xlsx"
A = pd.read_excel(P, sheet_name="ASHEET", dtype=object)
B = pd.read_excel(P, sheet_name="BSHEET", dtype=object)
amap = {str(x): r for x, r in zip(A["编号"], A.to_dict("records"))}
bm = B[B["匹配状态"].eq("已匹配") & B["关联e_id"].notna()]

DIR = re.compile(r"(?:面向|定向到|定向)([^)）;,，。]{1,30}?)(?:招生|就业|$)")
def regions(*vals):
    out=set()
    for v in vals:
        s=str(v or "")
        for m in DIR.finditer(s):
            x=m.group(1).strip()
            if x and x not in ("地方公安机关","铁路公安机关","移民机构","移民管理机构"):
                out.add(x)
    return out

rows=[]
for _,br in bm.iterrows():
    ar=amap.get(str(br["关联e_id"]))
    if ar is None: continue
    ars=regions(ar.get("专业组备注"),ar.get("专业备注"))
    brs=regions(br.get("专业备注"),br.get("招生类型"),br.get("专业组"),br.get("专业组名称"))
    if ars and brs and not (ars & brs):
        rows.append({
            "A编号":ar["编号"],"B_ID":br["b_id"],"A院校":ar["院校名称"],"B院校":br["院校"],
            "A专业":ar["专业名称"],"B专业":br["专业名称"],
            "A地区":"/".join(sorted(ars)),"B地区":"/".join(sorted(brs)),
            "A批次":ar["批次"],"B批次":br["批次"],"A组":ar["专业组代码"],"B组":br["专业组代码"],
            "A备注":ar["专业备注"],"B备注":br["专业备注"],
        })
pd.DataFrame(rows).to_csv("output/福建_地区冲突匹配检查.csv",index=False,encoding="utf-8-sig")
print("region conflicts",len(rows))
print(pd.DataFrame(rows).head(30).to_string(index=False,max_colwidth=50) if rows else "")
