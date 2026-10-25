# -*- coding: utf-8 -*-
"""结构化备注属性比较。

只比较解析后的业务属性，不做文本相似度。
返回 hard / penalty / score，供 resolver 做硬冲突和同分排序。
"""
from __future__ import annotations

MATCH = 1
UNKNOWN = 0
CONFLICT = -1

# 只有这些“身份型”项目才允许做硬冲突；实验班/专项等可能是附加属性
STRONG_PROJECTS = {
    "公费农科生", "公费师范生", "优师", "中外合作",
    "国际本科学术互认课程", "定向培养", "分段培养", "订单培养",
    "预科班", "民族班", "双学士学位",
}


def _sig(v):
    return "" if v is None else str(v)


def _list_sig(v):
    if not v:
        return ()
    return tuple(sorted(str(x) for x in v if x))


def compare_remark_struct(a, b):
    """a/b: remark_parser.parse_remark 的结果（可为 None）。

    hard: 业务上明确冲突，候选应淘汰；
    penalty: 非硬冲突惩罚；
    score: 同分时优先的匹配证据分。
    """
    if not a or not b:
        return {
            "hard": False, "penalty": 0, "score": 0,
            "states": {}, "matched": [], "conflicting": [], "unknown": [],
        }

    states = {}
    matched = []
    conflicting = []
    unknown = []
    penalty = 0
    score = 0
    hard = False

    # 1. 项目/培养类型：关键属性；支持一个备注多个项目
    aps = set(a.get("projects") or ([a.get("project")] if a.get("project") else []))
    bps = set(b.get("projects") or ([b.get("project")] if b.get("project") else []))
    adetail = _sig(a.get("project_detail"))
    bdetail = _sig(b.get("project_detail"))
    if adetail and bdetail:
        if adetail == bdetail:
            states["project"] = MATCH
            matched.append("project")
            score += 3
        else:
            states["project"] = CONFLICT
            conflicting.append("project_detail")
            hard = True
    elif aps and bps:
        if aps & bps:
            states["project"] = MATCH
            matched.append("project")
            score += 3
        elif (aps & STRONG_PROJECTS) and (bps & STRONG_PROJECTS):
            states["project"] = CONFLICT
            conflicting.append("project")
            hard = True
        else:
            # 实验班/专项/基地班等可能只是附加属性，不能硬淘汰
            states["project"] = UNKNOWN
            unknown.append("project")
            penalty += 1
    else:
        states["project"] = UNKNOWN
        unknown.append("project")
        if aps and not bps:
            # A 有明确项目、B 没写：B 可能是更粗粒度记录，不能当完全一致
            penalty += 2
        elif bps and not aps:
            penalty += 1

    # 2. 定向就业地区：关键属性
    ac, bc = _sig(a.get("employment_city")), _sig(b.get("employment_city"))
    if ac and bc:
        if ac == bc:
            states["employment_city"] = MATCH
            matched.append("employment_city")
            score += 4
        else:
            states["employment_city"] = CONFLICT
            conflicting.append("employment_city")
            hard = True
    else:
        states["employment_city"] = UNKNOWN
        unknown.append("employment_city")
        if ac and not bc:
            # A 指定就业城市、B 没写：优先给能对上的 B
            penalty += 4
        elif bc and not ac:
            penalty += 1

    # 3. 培养方向：双方均有且不同 -> 关键冲突；一方缺失 -> 未知
    ad, bd = _sig(a.get("training_direction")), _sig(b.get("training_direction"))
    if ad and bd:
        if ad == bd:
            states["training_direction"] = MATCH
            matched.append("training_direction")
            score += 2
        else:
            states["training_direction"] = CONFLICT
            conflicting.append("training_direction")
            hard = True
    else:
        states["training_direction"] = UNKNOWN
        unknown.append("training_direction")
        if ad and not bd:
            penalty += 2
        elif bd and not ad:
            penalty += 1

    # 4. 专业清单：双方均有时比较完整集合
    al = _list_sig(a.get("professional_list"))
    bl = _list_sig(b.get("professional_list"))
    if al and bl:
        if al == bl:
            states["professional_list"] = MATCH
            matched.append("professional_list")
            score += 4
        elif not set(al) & set(bl):
            # 专业清单解析容易受括号/条件文本干扰，先不做硬淘汰；
            # 完全不相交只作为强惩罚，避免把“同一项目但清单写法不同”误杀。
            states["professional_list"] = UNKNOWN
            conflicting.append("professional_list")
            penalty += 8
        else:
            # 部分重合：不能证实，也不能硬判冲突
            states["professional_list"] = UNKNOWN
            unknown.append("professional_list")
            penalty += 4
    else:
        states["professional_list"] = UNKNOWN
        unknown.append("professional_list")

    # 5. 校区：辅助属性，不硬冲突
    acampus = _sig(a.get("campus"))
    bcampus = _sig(b.get("campus"))
    if acampus and bcampus:
        if acampus == bcampus:
            states["campus"] = MATCH
            matched.append("campus")
            score += 1
        else:
            states["campus"] = CONFLICT
            conflicting.append("campus")
            penalty += 2
    else:
        states["campus"] = UNKNOWN
        unknown.append("campus")

    # 6. 招生限制/外语：附加条件，只记风险
    ar = _list_sig(a.get("admission_restrictions"))
    br = _list_sig(b.get("admission_restrictions"))
    if ar or br:
        if ar == br:
            states["restrictions"] = MATCH
            matched.append("restrictions")
        else:
            states["restrictions"] = UNKNOWN
            penalty += 1
    else:
        states["restrictions"] = UNKNOWN

    alang = _sig(a.get("language_requirement"))
    blang = _sig(b.get("language_requirement"))
    if alang and blang and alang != blang:
        states["language"] = CONFLICT
        penalty += 1
    elif alang and blang:
        states["language"] = MATCH
        matched.append("language")
    else:
        states["language"] = UNKNOWN

    # 收费不参与身份判断
    states["tuition"] = UNKNOWN

    return {
        "hard": hard,
        "penalty": int(penalty),
        "score": int(score),
        "states": states,
        "matched": matched,
        "conflicting": conflicting,
        "unknown": unknown,
    }


def compare_dicts(a, b):
    """便于测试的别名。"""
    return compare_remark_struct(a, b)
