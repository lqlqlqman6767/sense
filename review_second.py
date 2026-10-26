# -*- coding: utf-8 -*-
"""初版 REVIEW 的二次匹配。

只在初版 REVIEW A 与未使用 B 之间比较：
- 计划类型（A 专业组备注/专业性质/批次 vs B 招生类型/批次）
- 专业备注精确核心
- 关键词标签
- 批次
不做模糊相似度，不抢占初版已匹配 B。
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

import numpy as np
import pandas as pd


def _text(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return str(v)


def _plan_type(text):
    s = _text(text)
    for word, value in (
        ("国家专项", "国家专项"),
        ("地方专项", "地方专项"),
        ("高校专项", "高校专项"),
        ("自治区专项", "自治区专项"),
        ("苏区专项", "苏区专项"),
        ("乡村振兴专项", "乡村振兴专项"),
    ):
        if word in s:
            return value
    if "民族班" in s:
        return "民族班"
    if "普通类" in s or "普通批" in s or "本科普通批" in s or "本科批" in s:
        return "普通类"
    m = re.search(r"面向([^，,；;()（）]{2,16}?)(?:招生|就业)", s)
    if m:
        return "面向" + m.group(1)
    return None


def _raw(struct):
    if isinstance(struct, dict):
        return _text(struct.get("raw"))
    return _text(struct)


def _class_kind(text):
    """班型：基地 / 综合班 / 空。用于区分同名专业下的不同班。"""
    s = _text(text)
    if "基地" in s:
        return "基地"
    if "综合班" in s:
        return "综合班"
    return ""


def apply_second_pass(A_std, B_std, final):
    """返回 (更新后的 final, 二次匹配条数)。"""
    out = final.copy()
    used_b = set(out.loc[out["status"].eq("MATCH"), "bi"].dropna().astype(str))
    review = out[out["status"].eq("REVIEW")]
    if review.empty:
        return out, 0

    # A 位置 -> B 候选
    b_groups = defaultdict(list)
    for bp, row in B_std.iterrows():
        bid = str(row["b_id"])
        if bid in used_b:
            continue
        key = (row.get("school_id"), row.get("province"), row.get("major_base"))
        b_groups[key].append((bp, row))

    candidates = []
    for _, ar in review.iterrows():
        ap = int(ar["a_pos"])
        a = A_std.iloc[ap]
        key = (a.get("school_id"), a.get("province"), a.get("major_base"))
        a_plan = _plan_type(_raw(a.get("remark_struct")) + " " + _text(a.get("batch_name")))
        a_core = _text(a.get("remark_major_core"))
        a_kind = _class_kind(_raw(a.get("remark_struct")))
        a_subject = _text(a.get("subject"))
        a_mask = int(a.get("remark_mask") or 0) | int(a.get("major_name_mask") or 0)
        for bp, b in b_groups.get(key, []):
            b_plan = _plan_type(_raw(b.get("remark_struct")) + " " + _text(b.get("batch_name")))
            if a_plan and b_plan and a_plan != b_plan:
                continue
            b_subject = _text(b.get("subject"))
            if a_subject and b_subject and a_subject != b_subject:
                continue
            b_core = _text(b.get("remark_major_core"))
            b_kind = _class_kind(_raw(b.get("remark_struct")))
            if a_kind and b_kind and a_kind != b_kind:
                continue
            # A 没写班型时，不能去匹配明确写了基地/综合班的 B
            if not a_kind and b_kind:
                continue
            b_mask = int(b.get("remark_mask") or 0) | int(b.get("major_name_mask") or 0)

            score = 0
            if a_plan and b_plan and a_plan == b_plan:
                score += 40
            if a_subject and b_subject and a_subject == b_subject:
                score += 8
            if a_kind and b_kind and a_kind == b_kind:
                score += 30
            elif not a_kind and not b_kind:
                score += 5
            if a_core == b_core:
                score += 6
            shared = (a_mask & b_mask).bit_count()
            if shared:
                score += min(shared, 3) * 2
            if _text(a.get("batch_name")) and _text(a.get("batch_name")) == _text(b.get("batch_name")):
                score += 1
            if score <= 0:
                continue
            candidates.append({
                "a_pos": ap,
                "b_pos": int(bp),
                "b_id": str(b["b_id"]),
                "score": score,
                "plan": a_plan or b_plan or "",
                "kind": a_kind or b_kind or "",
            })

    if not candidates:
        return out, 0

    # 每个 A 只保留最高分；最高分并列则不选
    by_a = defaultdict(list)
    for c in candidates:
        by_a[c["a_pos"]].append(c)
    top_by_a = {}
    for ap, cs in by_a.items():
        top = max(c["score"] for c in cs)
        best = [c for c in cs if c["score"] == top]
        if len(best) == 1:
            top_by_a[ap] = best[0]

    # 每个 B 只能被一个 A 的最高分候选占用
    by_b = Counter(c["b_id"] for c in top_by_a.values())
    assignments = {}
    for ap, c in top_by_a.items():
        if by_b[c["b_id"]] == 1:
            assignments[ap] = c

    if not assignments:
        return out, 0

    for ap, c in assignments.items():
        idx = out.index[out["a_pos"].eq(ap)]
        if len(idx) == 0:
            continue
        i = idx[0]
        out.at[i, "status"] = "MATCH"
        out.at[i, "bi"] = c["b_id"]
        out.at[i, "rule"] = "R701"
        out.at[i, "level"] = "WEAK"
        out.at[i, "reason"] = "U02"
        out.at[i, "reason_detail"] = "二次匹配；计划类型/备注/批次复核"
        risk = out.at[i, "risk"]
        if not isinstance(risk, tuple):
            risk = tuple(risk) if risk else ()
        out.at[i, "risk"] = tuple(dict.fromkeys((*risk, "二次匹配")))
        out.at[i, "assignable"] = True
        out.at[i, "fallback"] = False
    return out, len(assignments)
