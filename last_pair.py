# -*- coding: utf-8 -*-
"""最后一对一：同院校+省份+专业，只剩 1 条 A 和 1 条 B 时直接配对。"""
from __future__ import annotations

from collections import defaultdict

import conflict_check

import pandas as pd


def _text(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return str(v)


def _known_conflict(a, b):
    """层次/批次/科类/专业组双方都有值且不同：末位一对一也不能覆盖。"""
    for col in ("layer", "subject", "major_group", "batch_name_std"):
        av, bv = _text(a.get(col)), _text(b.get(col))
        if av and bv and av != bv:
            return True
    return False


def apply_last_pair(A_std, B_std, final, guard=None):
    if guard is None:
        guard = conflict_check.default_guard
    """只处理 REVIEW A + 未使用 B；同组严格 1:1 才配对。

    用于已经没有任何其它候选、只剩一条 A 和一条 B 的情况。
    批次/科类/专业组明确冲突时仍不覆盖。
    """
    out = final.copy()
    used_b = set(out.loc[out["status"].eq("MATCH"), "bi"].dropna().astype(str))
    review = out[out["status"].eq("REVIEW")]
    if review.empty:
        return out, 0

    a_by_key = defaultdict(list)
    for _, row in review.iterrows():
        ap = int(row["a_pos"])
        a = A_std.iloc[ap]
        if pd.isna(a.get("school_id")) or pd.isna(a.get("province")) or pd.isna(a.get("major_base")):
            continue
        key = (a.get("school_id"), a.get("province"), a.get("major_base"), bool(a.get("collect", False)))
        a_by_key[key].append(ap)

    b_by_key = defaultdict(list)
    for bp, b in B_std.iterrows():
        bid = str(b["b_id"])
        if bid in used_b:
            continue
        if pd.isna(b.get("school_id")) or pd.isna(b.get("province")) or pd.isna(b.get("major_base")):
            continue
        key = (b.get("school_id"), b.get("province"), b.get("major_base"), bool(b.get("collect", False)))
        b_by_key[key].append((bp, b))

    assignments = []
    for key, aps in a_by_key.items():
        bs = b_by_key.get(key, [])
        if len(aps) == 1 and len(bs) == 1:
            ap, bp, b = aps[0], bs[0][0], bs[0][1]
            a = A_std.iloc[ap]
            if _known_conflict(a, b):
                continue
            if guard is not None and not guard("last_pair", A_std, B_std, ap, int(b["b_pos"])):
                continue
            assignments.append((ap, bp, b))

    if not assignments:
        return out, 0

    for ap, bp, b in assignments:
        idx = out.index[out["a_pos"].eq(ap)]
        if len(idx) == 0:
            continue
        i = idx[0]
        out.at[i, "status"] = "MATCH"
        out.at[i, "bi"] = str(b["b_id"])
        out.at[i, "rule"] = "R702"
        out.at[i, "level"] = "WEAK"
        out.at[i, "reason"] = "U02"
        out.at[i, "reason_detail"] = "末位一对一；科类/专业组冲突复核"
        risk = out.at[i, "risk"]
        if not isinstance(risk, tuple):
            risk = tuple(risk) if risk else ()
        out.at[i, "risk"] = tuple(dict.fromkeys((*risk, "末位一对一")))
        out.at[i, "assignable"] = True
        out.at[i, "fallback"] = False
    return out, len(assignments)
