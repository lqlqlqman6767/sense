# -*- coding: utf-8 -*-
"""R704 备注相似度补救（R703 之后）。

评分是通用的**无序片段字符二元组 Dice**：
1. 只取 A 专业备注 / B 关键字原文（``similarity_text``，旧合成帧回退 ``remark_major_core``）；
2. 只剥离显式 ``(办学地点…校区)`` 片段，裸地区（如 ``(成都市金堂县)``）保留；
3. 按括号/分号/标点/空白切成片段，片段顺序不参与比较；
4. 每个片段 NFKC + casefold 后取字符二元组多重集合（单片段退化为单字），
   Dice = 2*交集计数 / (两侧总计数)，空文本返回 0。
"""
from __future__ import annotations

import math
import numbers
import re
import unicodedata
from collections import Counter

import numpy as np
import pandas as pd

import config

# 只删“办学地点…”子短语，不删同括号内其他特色/地区；不贪婪跨括号
_CAMPUS_PHRASE_RE = re.compile(r"办学地点\s*[:：]?\s*[^,，;；()（）\[\]【】{}<>《》]*")
_SPLIT_RE = re.compile(r"[()（）\[\]【】{}<>《》,，、;；:：/\\|·\s]+")


def _text(v):
    if v is None:
        return ""
    try:
        if isinstance(v, float) and math.isnan(v):
            return ""
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    return str(v)


def _strip_campus(text):
    """只删除显式“办学地点…”子短语；保留同括号内长基/公费/地区等文字。"""
    return _CAMPUS_PHRASE_RE.sub(" ", _text(text))


def _tokens(text):
    s = unicodedata.normalize("NFKC", _strip_campus(text)).casefold()
    # Unicode P/S 类标点/符号只作分隔，不形成有效 token（.../---/（）/； 均不算文本）
    s = "".join(ch if unicodedata.category(ch)[0] not in ("P", "S") else " " for ch in s)
    bag = Counter()
    for segment in _SPLIT_RE.split(s):
        segment = "".join(ch for ch in segment if not ch.isspace())
        if not segment:
            continue
        if len(segment) == 1:
            bag[("1", segment)] += 1
        else:
            for i in range(len(segment) - 1):
                bag[("2", segment[i], segment[i + 1])] += 1
    return bag


def similarity_score(a_text, b_text):
    """通用无序片段 Dice 相似度，0.0~1.0；任一侧无有效文本返回 0.0。"""
    ta, tb = _tokens(a_text), _tokens(b_text)
    if not ta or not tb:
        return 0.0
    inter = sum(min(v, tb.get(k, 0)) for k, v in ta.items())
    total = sum(ta.values()) + sum(tb.values())
    return round(2.0 * inter / total, 6) if total else 0.0


def _row_text(row):
    """专用 similarity_text 字段存在时以其为准（空/None/NaN 也不回退）；仅旧帧缺字段才回退 core。"""
    try:
        if "similarity_text" in row:
            return _text(row.get("similarity_text"))
        return _text(row.get("remark_major_core"))
    except (AttributeError, TypeError):
        return ""


def _has_text(text):
    """有效文本以实际 token 为准；纯标点/空白不是有效备注。"""
    return bool(_tokens(text))


def score_pair(a, b):
    """兼容旧接口：用当前通用算法评分，不使用专业名称/批次文本填空。"""
    return similarity_score(_row_text(a), _row_text(b))


def _weak_pair(a_prof, b_prof):
    return (not a_prof) and bool(b_prof)


def _bounded(value, name, allow_zero):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} 必须是数字，实际为 {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} 不能为 NaN/inf")
    lo_ok = value >= 0 if allow_zero else value > 0
    if not lo_ok or value > 1:
        raise ValueError(f"{name} 超出范围")
    return value


def _assign(final, A_std, B_std, a_pos, b_pos, b_id, risk_detail):
    """写一条补救 MATCH；调用方保证一对一/guard 已检查。"""
    a_prof = A_std.iloc[int(a_pos)].get("prof_set")
    b_prof = B_std.iloc[int(b_pos)].get("prof_set")
    final.at[int(a_pos), "status"] = "MATCH"
    final.at[int(a_pos), "bi"] = str(b_id)
    final.at[int(a_pos), "rule"] = config.RULE_SIMILARITY
    final.at[int(a_pos), "level"] = "WEAK"
    final.at[int(a_pos), "reason"] = None
    final.at[int(a_pos), "reason_detail"] = risk_detail
    if _weak_pair(a_prof, b_prof):
        risk = list(final.at[int(a_pos), "risk"]) if final.at[int(a_pos), "risk"] is not None else []
        if config.RISK_PROF_EMPTY not in risk:
            risk.append(config.RISK_PROF_EMPTY)
        final.at[int(a_pos), "risk"] = tuple(risk)
    final.at[int(a_pos), "assignable"] = True


def run_fallback(A_std, B_std, final, threshold=None, gap=None, guard=None, trace=None):
    """返回 (final, 新增配对数)。

    先按合法候选得分从高到低锁定无歧义的一对一（A/B 均唯一最高），
    再在同分不唯一时保留 REVIEW；最后仅对本轮已有相似度成功的同一分组，
    在一侧无有效备注且 A/B 各剩唯一一条时补一对“残余唯一”。
    不重排已有 MATCH，不跨硬规则，不以行号/业务 ID 破同分。
    """
    if not getattr(config, "SIMILARITY_FALLBACK_ENABLED", False):
        return final, 0
    threshold = config.SIMILARITY_THRESHOLD if threshold is None else threshold
    gap = config.SIMILARITY_GAP if gap is None else gap
    threshold = _bounded(threshold, "SIMILARITY_THRESHOLD", allow_zero=False)
    gap = _bounded(gap, "SIMILARITY_GAP", allow_zero=True)

    final = final.reset_index(drop=True)
    status = final["status"].to_numpy(dtype=object)
    used = set(final.loc[status == "MATCH", "bi"].dropna().astype(str))
    b_free = (~B_std["b_id"].isin(used)).to_numpy()
    a_idx = np.flatnonzero(status != "MATCH")
    if len(a_idx) == 0 or not b_free.any():
        return final, 0

    keys = ["school_id", "province", "major_base", "collect"]
    a_part = A_std[keys + ["a_pos"]].copy()
    a_part["_text"] = [_row_text(A_std.iloc[i]) for i in a_part["a_pos"]]
    b_part = B_std[keys + ["b_pos", "b_id"]].copy()
    b_part["_text"] = [_row_text(B_std.iloc[i]) for i in b_part["b_pos"]]
    b_part = b_part[b_free].copy()

    merged = a_part.merge(b_part, on=keys, how="inner", suffixes=("_a", "_b"))
    merged = merged[merged["a_pos"].isin(a_idx)].copy()
    if len(merged) == 0:
        return final, 0

    # 每条合法边先过共用 guard；硬冲突最高分不能挡住兼容次高
    rows = []
    for _, row in merged.iterrows():
        a_pos, b_pos = int(row["a_pos"]), int(row["b_pos"])
        text_a, text_b = _text(row["_text_a"]), _text(row["_text_b"])
        if not _has_text(text_a) or not _has_text(text_b):
            continue
        allowed = guard is None or guard("similarity", A_std, B_std, a_pos, b_pos)
        score = similarity_score(text_a, text_b)
        if trace is not None:
            trace.append({"kind": "candidate", "a_pos": a_pos, "b_pos": b_pos,
                          "b_id": str(row["b_id"]), "score": score,
                          "guard": bool(allowed),
                          "reason": "" if allowed else "guard_rejected"})
        if not allowed:
            continue
        if score <= 0:
            continue
        rows.append({"a_pos": a_pos, "b_pos": b_pos, "b_id": str(row["b_id"]),
                     "score": score, "key": tuple(row[k] for k in keys)})
    if not rows:
        return final, 0

    used_a = set()
    used_b = set()
    success_keys = set()
    added = 0

    # 得分层从高到低；同层反复清理，直到没有新的唯一最高对
    for level in sorted({r["score"] for r in rows if r["score"] >= threshold}, reverse=True):
        while True:
            remaining = [r for r in rows if r["a_pos"] not in used_a
                         and r["b_pos"] not in used_b and r["score"] >= threshold]
            if not remaining:
                break
            a_top = {}
            for r in remaining:
                a_top.setdefault(r["a_pos"], []).append(r)
            b_top = {}
            for r in remaining:
                b_top.setdefault(r["b_pos"], []).append(r)
            picks = []
            for a_pos, grp in a_top.items():
                top = max(x["score"] for x in grp)
                if top != level:
                    continue
                top_rows = [x for x in grp if x["score"] == level]
                if len(top_rows) != 1:
                    continue  # A 同分多 B：不按行号/ID 破同分
                second = max((x["score"] for x in grp if x["score"] < level), default=0.0)
                if gap and top - second < gap:
                    continue
                b_pos = top_rows[0]["b_pos"]
                b_grp = b_top.get(b_pos, [])
                b_max = max((x["score"] for x in b_grp), default=0.0)
                if b_max != level:
                    continue
                b_top_rows = [x for x in b_grp if x["score"] == level]
                if len(b_top_rows) != 1:
                    continue  # B 同分多 A：复核
                picks.append(top_rows[0])
            if not picks:
                break
            for r in picks:
                if r["a_pos"] in used_a or r["b_pos"] in used_b:
                    continue
                _assign(final, A_std, B_std, r["a_pos"], r["b_pos"], r["b_id"],
                        f"相似度{ r['score']:.6f}")
                if trace is not None:
                    trace.append({"kind": "selected", "a_pos": r["a_pos"],
                                  "b_pos": r["b_pos"], "b_id": r["b_id"],
                                  "score": r["score"], "reason": "similarity"})
                used_a.add(r["a_pos"]); used_b.add(r["b_pos"])
                success_keys.add(r["key"])
                added += 1

    # 残余唯一：只在本轮相似度成功过的同一分组；A/B 各剩唯一且至少一侧无有效文本
    for key in success_keys:
        rem_a = []
        for i, row in a_part.iterrows():
            a_pos = int(row["a_pos"])
            if a_pos in used_a or str(final.at[a_pos, "status"]) == "MATCH":
                continue
            if tuple(row[k] for k in keys) == key:
                rem_a.append(a_pos)
        rem_b = []
        for i, row in b_part.iterrows():
            b_pos = int(row["b_pos"])
            if b_pos in used_b:
                continue
            if tuple(row[k] for k in keys) == key:
                rem_b.append((b_pos, str(row["b_id"])))
        if len(rem_a) != 1 or len(rem_b) != 1:
            continue
        a_pos = rem_a[0]; b_pos, b_id = rem_b[0]
        at = _row_text(A_std.iloc[a_pos])
        bt = _row_text(B_std.iloc[b_pos])
        if _has_text(at) and _has_text(bt):
            continue  # 双方都有有效 token 却低于下限：不允许用“唯一”绕过
        if guard is not None and not guard("similarity_residual", A_std, B_std, a_pos, b_pos):
            continue
        _assign(final, A_std, B_std, a_pos, b_pos, b_id, "残余唯一")
        if trace is not None:
            trace.append({"kind": "selected", "a_pos": a_pos, "b_pos": b_pos,
                          "b_id": b_id, "score": 0.0, "reason": "residual_unique"})
        used_a.add(a_pos); used_b.add(b_pos)
        added += 1

    return final, added
