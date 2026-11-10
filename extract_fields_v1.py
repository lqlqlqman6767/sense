# -*- coding: utf-8 -*-
"""第一版：从最新匹配结果中提取地区/方向/班型/计划/衔接专业候选。

只输出核查结果，不改匹配逻辑。
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

import normalizer as nz

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"
SOURCE = OUT / "匹配结果_福建_冲突不匹配.xlsx"

REGION_PATTERNS = (
    # 括号里的“面向龙岩”，即使没有“招生/就业”后缀也要提取
    re.compile(r"[（(]面向([^（）()]{2,50})[）)]"),
    re.compile(r"面向(.{2,50}?)(?:招生|就业|生源|考生)"),
    re.compile(r"定向(?:到|至)?(.{2,50}?)(?:就业|工作|招生)"),
    # 履约范围里可能嵌套括号，不能遇到第一个 ) 就截断
    re.compile(r"履约任教范围[:：]([^。；;]+)"),
)
REGION_BAD = re.compile(r"(校区|办学地点|地址|公安机关|移民|铁路|地方|招生章程|不招|色盲|色弱|计划|预科|班|方向|专业|学院|大学|学校|公安|军|师范|医学|护理|实验|合作|专项|批|类|海军|军队|部队|机关)")
REGION_SUFFIX = ("省", "市", "县", "区", "州", "盟", "旗")

DIRECTION_RE = re.compile(r"[（(]([^（）()]{2,30}?(?:方向|班|实验班))[）)]")
DIRECTION_BAD = re.compile(r"(校区|办学|地址|不招|色盲|色弱|选科|语种|预科|专业|学院|大学|学校|普通|专项|计划|类)")

CLASS_RE = re.compile(r"(基地|综合班|实验班|创新班|卓越班)")
ARTICULATION_RE = re.compile(r"衔接(.{2,30}?)专业")
PLAN_WORDS = (
    "国家专项", "地方专项", "高校专项", "苏区专项", "乡村振兴专项",
    "自治区专项", "民族班", "公费师范", "优师专项", "免费医学",
    "中外合作",
)
PLAN_BAD = re.compile(r"(不招|色盲|色弱|校区|办学地点|选科|语种)")


def txt(v):
    return nz.norm_text(v) or ""


def field_text(*vals):
    return " ".join(x for x in (txt(v) for v in vals) if x)


def norm_region(v):
    s = txt(v).strip(" :：,，;；。")
    s = re.sub(r"(招生|就业|工作|生源|考生)$", "", s)
    s = re.sub(r"地区$", "市", s)
    s = s.strip(" :：,，;；。")
    # 只去掉不配对的右括号；保留“福州市(非主城区)”里的闭合括号
    while s.endswith(")") and s.count(")") > s.count("("):
        s = s[:-1].rstrip()
    return s


def split_region_list(s):
    """按顶层顿号/逗号切分，保留“福州市(非主城区)”整体。"""
    parts, buf, depth = [], [], 0
    for ch in s:
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        if depth == 0 and ch in "、,，;；/":
            parts.append("".join(buf)); buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


def valid_region(s):
    if not s or len(s) < 2:
        return False
    if REGION_BAD.search(s):
        return False
    return True


def regions(text):
    out = []
    for pat in REGION_PATTERNS:
        for m in pat.finditer(text):
            raw = norm_region(m.group(1))
            if not raw:
                continue
            for part in split_region_list(raw):
                p = norm_region(part)
                if valid_region(p):
                    out.append(p)
    return list(dict.fromkeys(out))


def directions(text):
    out = []
    for m in DIRECTION_RE.finditer(text):
        p = txt(m.group(1))
        if p and not DIRECTION_BAD.search(p) and not PLAN_BAD.search(p):
            out.append(p)
    return list(dict.fromkeys(out))


def classes(text):
    out = []
    for m in CLASS_RE.finditer(text):
        p = m.group(1)
        if p == "基地":
            out.append("基地")
        elif p:
            out.append(p)
    return list(dict.fromkeys(out))


def articulations(text):
    out = []
    for m in ARTICULATION_RE.finditer(text):
        p = txt(m.group(1))
        if p:
            out.append(p)
    return list(dict.fromkeys(out))


def plans(text):
    out = []
    for p in PLAN_WORDS:
        if p in text and not PLAN_BAD.search(text[:max(0, text.find(p))][-4:]):
            out.append(p)
    return list(dict.fromkeys(out))


def confidence_region(vals):
    if not vals:
        return "无"
    if all(any(v.endswith(s) for s in REGION_SUFFIX) for v in vals):
        return "高"
    return "中"


def main():
    a = pd.read_excel(SOURCE, sheet_name="ASHEET", dtype=object)
    b = pd.read_excel(SOURCE, sheet_name="BSHEET", dtype=object)

    arows = []
    for _, r in a.iterrows():
        text = field_text(r.get("专业备注"), r.get("专业组备注"))
        rs = regions(text)
        arows.append({
            "A编号": r.get("编号"), "A院校": r.get("院校名称"), "A生源地": r.get("生源地"),
            "A专业": r.get("专业名称"), "A状态": r.get("match_status"),
            "A备注": text, "A地区": "|".join(rs), "A地区置信度": confidence_region(rs),
            "A方向": "|".join(directions(text)), "A班型": "|".join(classes(text)),
            "A计划类型": "|".join(plans(text)), "A衔接专业": "|".join(articulations(text)),
        })
    brows = []
    for _, r in b.iterrows():
        text = field_text(r.get("专业备注"), r.get("专业组"), r.get("专业组名称"), r.get("招生类型"))
        rs = regions(text)
        brows.append({
            "B_ID": r.get("b_id"), "B院校": r.get("院校"), "B省份": r.get("省份"),
            "B专业": r.get("专业名称"), "B状态": r.get("匹配状态"),
            "B备注": text, "B地区": "|".join(rs), "B地区置信度": confidence_region(rs),
            "B方向": "|".join(directions(text)), "B班型": "|".join(classes(text)),
            "B计划类型": "|".join(plans(text)), "B衔接专业": "|".join(articulations(text)),
        })

    adf, bdf = pd.DataFrame(arows), pd.DataFrame(brows)

    # 同院校同省份同专业配对，输出字段关系
    a = a.reset_index(drop=True)
    b = b.reset_index(drop=True)
    for df, scol, pcol, mcol in ((a, "院校名称", "生源地", "专业名称"),
                                  (b, "院校", "省份", "专业名称")):
        df["_s"] = df[scol].map(nz.norm_school)
        df["_p"] = df[pcol].map(nz.norm_province if scol == "院校名称" else nz.norm_province_name)
        df["_m"] = df[mcol].map(nz.split_major_name).map(lambda x: x[0] if x else None)
        df["_r"] = df.apply(lambda r: field_text(r.get("专业备注"), r.get("专业组备注")), axis=1) if scol == "院校名称" else df.apply(lambda r: field_text(r.get("专业备注"), r.get("专业组"), r.get("专业组名称"), r.get("招生类型")), axis=1)
        df["_reg"] = df["_r"].map(lambda x: tuple(regions(x)))
        df["_dir"] = df["_r"].map(lambda x: tuple(directions(x)))
        df["_cls"] = df["_r"].map(lambda x: tuple(classes(x)))

    ag, bg = defaultdict(list), defaultdict(list)
    for i, r in a.iterrows():
        ag[(r["_s"], r["_p"], r["_m"])].append(i)
    for i, r in b.iterrows():
        bg[(r["_s"], r["_p"], r["_m"])].append(i)

    pair_rows = []
    for key, ais in ag.items():
        bis = bg.get(key, [])
        for ai in ais:
            ar = a.loc[ai]
            for bi in bis:
                br = b.loc[bi]
                def rel(x, y):
                    if not x and not y: return "都无"
                    if not x or not y: return "一方无"
                    if set(x) == set(y): return "一致"
                    if set(x) & set(y): return "部分"
                    return "冲突"
                pair_rows.append({
                    "A编号": ar["编号"], "B_ID": br["b_id"],
                    "A院校": ar["院校名称"], "B院校": br["院校"],
                    "A专业": ar["专业名称"], "B专业": br["专业名称"],
                    "A地区": "|".join(ar["_reg"]), "B地区": "|".join(br["_reg"]),
                    "地区关系": rel(ar["_reg"], br["_reg"]),
                    "A方向": "|".join(ar["_dir"]), "B方向": "|".join(br["_dir"]),
                    "方向关系": rel(ar["_dir"], br["_dir"]),
                    "A班型": "|".join(ar["_cls"]), "B班型": "|".join(br["_cls"]),
                    "班型关系": rel(ar["_cls"], br["_cls"]),
                    "A计划": "|".join(plans(ar["_r"])), "B计划": "|".join(plans(br["_r"])),
                })

    # 汇总
    summary = []
    for label, df, cols in (("A", adf, ["A地区", "A方向", "A班型", "A计划类型", "A衔接专业"]),
                            ("B", bdf, ["B地区", "B方向", "B班型", "B计划类型", "B衔接专业"])):
        for col in cols:
            c = Counter()
            for v in df[col].fillna(""):
                if str(v): c.update(str(v).split("|"))
            for val, n in c.most_common(50):
                summary.append({"来源": label, "字段": col, "值": val, "出现次数": n})

    pair_df = pd.DataFrame(pair_rows)
    stats = []
    for col in ["地区关系", "方向关系", "班型关系"]:
        if col in pair_df.columns:
            for val, n in pair_df[col].value_counts().items():
                stats.append({"比较项": col, "结果": val, "配对数": int(n)})

    notes = pd.DataFrame([
        {"项目": "数据来源", "说明": "output/匹配结果_福建_冲突不匹配.xlsx"},
        {"项目": "A行数", "说明": len(adf)},
        {"项目": "B行数", "说明": len(bdf)},
        {"项目": "同专业A/B配对", "说明": len(pair_rows)},
        {"项目": "地区提取", "说明": "面向/定向/履约任教范围 + 行政区尾字校验；保留多个值"},
        {"项目": "方向提取", "说明": "括号内包含方向/班/实验班；过滤校区、限制、计划类"},
        {"项目": "班型提取", "说明": "基地/综合班/实验班/创新班/卓越班"},
        {"项目": "计划类型", "说明": "国家专项/地方专项/民族班/公费师范等"},
        {"项目": "衔接专业", "说明": "衔接XX专业"},
        {"项目": "重要限制", "说明": "这是候选提取版，不改匹配；置信度低/无法提取的不能硬判"},
    ])

    with pd.ExcelWriter(OUT / "字段提取_第一版_福建_v2.xlsx") as w:
        notes.to_excel(w, sheet_name="说明", index=False)
        adf.head(100).to_excel(w, sheet_name="A抽样", index=False)
        bdf.head(100).to_excel(w, sheet_name="B抽样", index=False)
        adf[adf["A地区"].fillna("").ne("")].head(100).to_excel(w, sheet_name="A地区样例", index=False)
        adf[adf["A方向"].fillna("").ne("")].head(100).to_excel(w, sheet_name="A方向样例", index=False)
        bdf[bdf["B班型"].fillna("").ne("")].head(100).to_excel(w, sheet_name="B班型样例", index=False)
        adf.to_excel(w, sheet_name="A提取", index=False)
        bdf.to_excel(w, sheet_name="B提取", index=False)
        pd.DataFrame(summary).to_excel(w, sheet_name="汇总", index=False)
        pair_df.to_excel(w, sheet_name="同专业字段关系", index=False)
        pd.DataFrame(stats).to_excel(w, sheet_name="字段关系统计", index=False)

    print("A", len(adf), "B", len(bdf), "pairs", len(pair_rows))
    print("A地区", sum(bool(x) for x in adf["A地区"]), "B地区", sum(bool(x) for x in bdf["B地区"]))
    print("A方向", sum(bool(x) for x in adf["A方向"]), "B方向", sum(bool(x) for x in bdf["B方向"]))
    print("A班型", sum(bool(x) for x in adf["A班型"]), "B班型", sum(bool(x) for x in bdf["B班型"]))
    print(pd.DataFrame(stats).to_string(index=False))



if __name__ == "__main__":
    main()
