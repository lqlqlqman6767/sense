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
from functools import lru_cache

import numpy as np
import pandas as pd

import config
import hard_rules as hr

# 只删“办学地点…”子短语与纯学费数字（如 5720元/年），不删地区/特色；不贪婪跨括号
_CAMPUS_PHRASE_RE = re.compile(r"办学地点\s*[:：]?\s*[^,，;；()（）\[\]【】{}<>《》]*")
_TUITION_RE = re.compile(r"\d+(?:\.\d+)?\s*元(?:\s*/\s*(?:学)?年)?")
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
    """删除显式“办学地点…”子短语与纯学费金额；保留同括号内长基/公费/地区等文字。"""
    s = _CAMPUS_PHRASE_RE.sub(" ", _text(text))
    return _TUITION_RE.sub(" ", s)


@lru_cache(maxsize=16384)
def _norm_segments(text):
    """与 _tokens_tuple 同口径清洗后切出的有效片段元组（去空白、小写、NFKC）。"""
    s = unicodedata.normalize("NFKC", _strip_campus(text)).casefold()
    s = "".join(ch if unicodedata.category(ch)[0] not in ("P", "S") else " " for ch in s)
    segs = []
    for segment in _SPLIT_RE.split(s):
        segment = "".join(ch for ch in segment if not ch.isspace())
        if segment:
            segs.append(segment)
    return tuple(segs)


@lru_cache(maxsize=16384)
def _tokens_tuple(text):
    bag = Counter()
    for segment in _norm_segments(text):
        if len(segment) == 1:
            bag[("1", segment)] += 1
        else:
            for i in range(len(segment) - 1):
                bag[("2", segment[i], segment[i + 1])] += 1
    return tuple(bag.items())


def _tokens(text):
    return Counter(dict(_tokens_tuple(_text(text))))


def match_stats(a_text, b_text):
    """返回 (dice相似度, B覆盖度, 命中token签名元组)。任一侧无有效文本返回 (0.0, 0.0, ())。"""
    ta_items = _tokens_tuple(_text(a_text))
    tb_items = _tokens_tuple(_text(b_text))
    if not ta_items or not tb_items:
        return 0.0, 0.0, ()
    tb = dict(tb_items)
    matched = []
    inter = 0
    for k, v in ta_items:
        bv = tb.get(k, 0)
        if bv:
            m = v if v < bv else bv
            inter += m
            matched.append((k, m))
    if not inter:
        return 0.0, 0.0, ()
    total_a = sum(v for _, v in ta_items)
    total_b = sum(v for _, v in tb_items)
    dice = round(2.0 * inter / (total_a + total_b), 6) if (total_a + total_b) else 0.0
    b_cov = inter / total_b if total_b else 0.0
    matched.sort()
    return dice, b_cov, tuple(matched)


def similarity_score(a_text, b_text):
    """通用无序片段 Dice 相似度，0.0~1.0；任一侧无有效文本返回 0.0。"""
    return match_stats(a_text, b_text)[0]


def has_multi_b_tie(a_text, b_texts):
    """判断 A 对多个正分候选 B 是否构成“1对多/无实质区分”的伪破平。

    满足任一条件即视为并列，不得凭 Dice 字长偏差强选其一：
    1. 1 对多片段覆盖并列：存在 >=2 条 B 在最大完整片段命中 (命中数>=1, 命中比例) 上并列，
       且各自命中的片段集合不同（如 A 备注列举多个区名，4 字区名比 3 字区名多 1 个二元组）；
    2. 同局部泛词并列：Dice 最高分 B 仅部分覆盖 (b_cov < 1.0)，且至少有另一条正分 B
       与它命中了完全相同的局部 token 子集（仅因 B 文本更短而 Dice 更高）。
    """
    a_segs = _norm_segments(_text(a_text))
    if not a_segs or len(b_texts) < 2:
        return False
    a_joined = "".join(a_segs)

    # 检查 1：1 对多完整片段命中并列（仅在分值相近 >= 0.5*top_dice 的平行候选间生效，
    # 排除一个候选是另一候选的子串/前缀如 ABC vs AB，以及 2 字泛词“师范(0.25)”误拦 5 字精准词“润之英才班(0.80)”）
    scored_all = []
    for bt in b_texts:
        dice, b_cov, mkey = match_stats(a_text, bt)
        if dice > 0:
            scored_all.append((bt, dice, b_cov, mkey))
    if len(scored_all) < 2:
        return False
    top_dice = max(x[1] for x in scored_all)

    seg_scores = []
    for bt, dice, _cov, _mkey in scored_all:
        if dice < 0.5 * top_dice:
            continue
        b_segs = [seg for seg in _norm_segments(_text(bt)) if len(seg) >= 2]
        if not b_segs:
            continue
        hit_segs = frozenset(seg for seg in b_segs if seg in a_joined)
        if hit_segs:
            seg_scores.append((len(hit_segs), len(hit_segs) / len(b_segs), hit_segs))
    if len(seg_scores) >= 2:
        best_pair = max((h, r) for h, r, _ in seg_scores)
        top_sets = list({hs for h, r, hs in seg_scores if (h, r) == best_pair})
        if len(top_sets) >= 2:
            # 确认至少存在一对命中集合互不包含、且各自独有片段互不为子串（真正的 1 对多，如 门头沟区 vs 房山区）
            has_disjoint = False
            for idx1 in range(len(top_sets)):
                for idx2 in range(idx1 + 1, len(top_sets)):
                    d1 = top_sets[idx1] - top_sets[idx2]
                    d2 = top_sets[idx2] - top_sets[idx1]
                    if d1 and d2 and not any(s1 in s2 or s2 in s1 for s1 in d1 for s2 in d2):
                        has_disjoint = True
                        break
                if has_disjoint:
                    break
            if has_disjoint:
                return True

    # 检查 2：最高 Dice 候选仅部分覆盖 B，且与另一候选命中完全相同的局部 token 子集
    top_items = [x for x in scored_all if x[1] == top_dice]
    if len(top_items) == 1:
        _, _, top_cov, top_mkey = top_items[0]
        if top_cov < 1.0 and sum(1 for _, _, _, mkey in scored_all if mkey == top_mkey) >= 2:
            return True
    return False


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
    return bool(_tokens_tuple(_text(text)))


def _field_equal(a, b):
    """双方都非空且相等才算一致；缺失不算一致。"""
    sa, sb = _text(a).strip(), _text(b).strip()
    return 1 if (sa and sb and sa == sb) else 0


def _tie_key(A_std, B_std, a_pos, b_pos):
    """R704 文本分完全相同时的证据序（不按行号/ID）。"""
    a = A_std.iloc[int(a_pos)]
    b = B_std.iloc[int(b_pos)]
    a_prof = a.get("prof_set")
    b_prof = b.get("prof_set")
    cat = hr.prof_category(a_prof, b_prof)
    prof_q = 2 if cat in ("both_empty", "consistent") else (1 if cat == "one_empty" else 0)
    # 备注存在性一致：双方都有实质文本或双方都没有=2；只有一侧有=0。
    a_has = _has_text(_row_text(a))
    b_has = _has_text(_row_text(b))
    exist_q = 2 if a_has == b_has else 0
    a_kw = int(a.get("keyword_mask", 0) or 0)
    b_kw = int(b.get("keyword_mask", 0) or 0)
    a_rm = int(a.get("remark_mask", 0) or 0)
    b_rm = int(b.get("remark_mask", 0) or 0)
    return (
        prof_q, exist_q,
        _field_equal(a.get("subject"), b.get("subject")),
        _field_equal(a.get("major_group"), b.get("major_group")),
        _field_equal(a.get("batch_nature"), b.get("batch_nature")),
        _field_equal(a.get("layer"), b.get("layer")),
        (a_kw & b_kw).bit_count(),
        int(a.get("remark_struct_score", 0) or 0),
        -int(a.get("remark_struct_penalty", 0) or 0),
        (a_rm & b_rm).bit_count(),
    )


def score_pair(a, b):
    """兼容旧接口：用当前通用算法评分，不使用专业名称/批次文本填空。"""
    return similarity_score(_row_text(a), _row_text(b))


def _weak_pair(a_prof, b_prof):
    return (not a_prof) != (not b_prof)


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


def _frame_texts(frame):
    """列式提取相似度文本，避免逐行 iloc；规则与 _row_text 严格一致。"""
    if "similarity_text" in frame.columns:
        return [_text(v) for v in frame["similarity_text"].to_numpy(dtype=object)]
    if "remark_major_core" in frame.columns:
        return [_text(v) for v in frame["remark_major_core"].to_numpy(dtype=object)]
    return [""] * len(frame)


def run_fallback(A_std, B_std, final, threshold=None, gap=None, guard=None, trace=None,
                 batch_guard=None):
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
    req_keys = keys[:3]
    a_texts_all = _frame_texts(A_std)
    b_texts_all = _frame_texts(B_std)
    a_has_all = [_has_text(t) for t in a_texts_all]
    b_has_all = [_has_text(t) for t in b_texts_all]

    a_req_ok = A_std[req_keys].notna().all(axis=1).to_numpy()
    b_req_ok = B_std[req_keys].notna().all(axis=1).to_numpy()
    a_part = A_std.loc[a_req_ok, keys + ["a_pos"]].copy()
    a_part["_text"] = [a_texts_all[int(i)] for i in a_part["a_pos"]]
    b_part = B_std.loc[b_free & b_req_ok, keys + ["b_pos", "b_id"]].copy()
    b_part["_text"] = [b_texts_all[int(i)] for i in b_part["b_pos"]]

    merged = a_part.merge(b_part, on=keys, how="inner", suffixes=("_a", "_b"))
    merged = merged[merged["a_pos"].isin(a_idx)].copy()
    if len(merged) == 0:
        return final, 0

    # 先筛出双方均有有效文本的候选对，再统一批量过 guard（与逐对语义一致）
    m_apos = merged["a_pos"].to_numpy(dtype=np.int64)
    m_bpos = merged["b_pos"].to_numpy(dtype=np.int64)
    m_bids = merged["b_id"].astype(str).to_numpy(dtype=object)
    m_keys = list(zip(*(merged[k].to_numpy(dtype=object) for k in keys)))

    cand_indices = [
        idx for idx in range(len(merged))
        if a_has_all[int(m_apos[idx])] and b_has_all[int(m_bpos[idx])]
    ]
    if cand_indices:
        c_apos = [int(m_apos[idx]) for idx in cand_indices]
        c_bpos = [int(m_bpos[idx]) for idx in cand_indices]
        if batch_guard is not None:
            allowed_list = list(batch_guard("similarity", A_std, B_std, c_apos, c_bpos))
        elif guard is not None:
            allowed_list = [bool(guard("similarity", A_std, B_std, ap, bp))
                            for ap, bp in zip(c_apos, c_bpos)]
        else:
            allowed_list = [True] * len(cand_indices)
    else:
        allowed_list = []

    rows = []
    for idx, allowed in zip(cand_indices, allowed_list):
        a_pos, b_pos = int(m_apos[idx]), int(m_bpos[idx])
        score = similarity_score(a_texts_all[a_pos], b_texts_all[b_pos])
        bid = str(m_bids[idx])
        if trace is not None:
            trace.append({"kind": "candidate", "a_pos": a_pos, "b_pos": b_pos,
                          "b_id": bid, "score": score,
                          "guard": bool(allowed),
                          "reason": "" if allowed else "guard_rejected"})
        if not allowed or score <= 0:
            continue
        rows.append({"a_pos": a_pos, "b_pos": b_pos, "b_id": bid,
                     "score": score, "key": m_keys[idx]})
    used_a = set()
    used_b = set()
    # 记录已有相似度成功的分组：含本轮 R704 成功，以及前置全局分配阶段
    # 已通过并列组相似度（RULE_SIMILARITY）成功配对的同分组，保证“残余唯一”不漏配。
    success_keys = set()
    if "rule" in final.columns:
        prev_sim_mask = (status == "MATCH") & (final["rule"].to_numpy(dtype=object) == config.RULE_SIMILARITY)
        if prev_sim_mask.any():
            if "a_pos" in final.columns:
                prev_apos = set(int(x) for x in final.loc[prev_sim_mask, "a_pos"])
            else:
                prev_apos = set(int(x) for x in np.flatnonzero(prev_sim_mask))
            for a_pos_v, mkey in zip(
                a_part["a_pos"].to_numpy(dtype=np.int64),
                zip(*(a_part[k].to_numpy(dtype=object) for k in keys)),
            ):
                if int(a_pos_v) in prev_apos:
                    success_keys.add(mkey)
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
                if len(grp) >= 2 and has_multi_b_tie(
                    a_texts_all[a_pos], [b_texts_all[x["b_pos"]] for x in grp]
                ):
                    continue  # 1 对多 / 同局部泛词伪破平：不配，留复核
                top = max(x["score"] for x in grp)
                if top != level:
                    continue
                top_rows = [x for x in grp if x["score"] == level]
                if len(top_rows) > 1:
                    tie_candidates = [(_tie_key(A_std, B_std, x["a_pos"], x["b_pos"]), x)
                                      for x in top_rows]
                    best = max(k for k, _x in tie_candidates)
                    winners = [x for k, x in tie_candidates if k == best]
                    if len(winners) != 1:
                        continue  # 三条证据仍全同：不按行号/ID 破同分
                    top_rows = winners
                if len(top_rows) != 1:
                    continue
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
                if len(b_grp) >= 2:
                    _, top_cov, top_mkey = match_stats(a_texts_all[a_pos], b_texts_all[b_pos])
                    if top_cov < 1.0:
                        top_toks = {k for k, _ in top_mkey}
                        top_pp = hr.prof_pref(
                            A_std.iloc[int(a_pos)].get("prof_set"),
                            B_std.iloc[int(b_pos)].get("prof_set"),
                        )
                        blocked_partial = False
                        for x in b_grp:
                            if x["a_pos"] == a_pos:
                                continue
                            _, _, x_mkey = match_stats(a_texts_all[x["a_pos"]], b_texts_all[b_pos])
                            x_toks = {k for k, _ in x_mkey}
                            if top_toks <= x_toks:
                                x_pp = hr.prof_pref(
                                    A_std.iloc[int(x["a_pos"])].get("prof_set"),
                                    B_std.iloc[int(b_pos)].get("prof_set"),
                                )
                                # 若竞争者命中严格更多 B token（如 {民族,专项} ⊃ {专项}），
                                # 或命中相同局部泛词且标签偏好不更差，则最高 Dice 仅源于短文本分母，不配
                                if len(x_toks) > len(top_toks) or x_pp >= top_pp:
                                    blocked_partial = True
                                    break
                        if blocked_partial:
                            continue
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

    # 残余唯一：只在本轮相似度成功过的分组内；分组键在院校/省份/专业/征集之外
    # 追加**科类**与**专业标签**，历史与物理、不同标签各算一组；A/B 各剩唯一才补配。
    a_subj_col = A_std["subject"].to_numpy(dtype=object) if "subject" in A_std.columns else [None] * len(A_std)
    a_prof_col = A_std["prof_set"].to_numpy(dtype=object) if "prof_set" in A_std.columns else [None] * len(A_std)
    b_subj_col = B_std["subject"].to_numpy(dtype=object) if "subject" in B_std.columns else [None] * len(B_std)
    b_prof_col = B_std["prof_set"].to_numpy(dtype=object) if "prof_set" in B_std.columns else [None] * len(B_std)

    def _fine_key(is_a, pos):
        pos = int(pos)
        if is_a:
            return (a_subj_col[pos], a_prof_col[pos])
        return (b_subj_col[pos], b_prof_col[pos])

    free_a = {}
    a_part_keys = list(zip(*(a_part[k].to_numpy(dtype=object) for k in keys)))
    for a_pos_v, mkey in zip(a_part["a_pos"].to_numpy(dtype=np.int64), a_part_keys):
        a_pos = int(a_pos_v)
        if a_pos in used_a or str(final.at[a_pos, "status"]) == "MATCH":
            continue
        if mkey not in success_keys:
            continue
        free_a.setdefault((mkey,) + _fine_key(True, a_pos), []).append(a_pos)

    free_b = {}
    b_part_keys = list(zip(*(b_part[k].to_numpy(dtype=object) for k in keys)))
    b_part_pos = b_part["b_pos"].to_numpy(dtype=np.int64)
    b_part_bid = b_part["b_id"].astype(str).to_numpy(dtype=object)
    for b_pos_v, bid, mkey in zip(b_part_pos, b_part_bid, b_part_keys):
        b_pos = int(b_pos_v)
        if b_pos in used_b:
            continue
        if mkey not in success_keys:
            continue
        free_b.setdefault((mkey,) + _fine_key(False, b_pos), []).append((b_pos, str(bid)))

    res_cands = []
    for fine, rem_a in free_a.items():
        rem_b = free_b.get(fine, [])
        if len(rem_a) != 1 or len(rem_b) != 1:
            continue
        a_pos = rem_a[0]; b_pos, b_id = rem_b[0]
        score = similarity_score(a_texts_all[a_pos], b_texts_all[b_pos])
        # 组内只剩这一对：相似度 > 0 就可以配；双方都有文本但相似度为 0 仍不配
        if a_has_all[a_pos] and b_has_all[b_pos] and score <= 0:
            continue
        res_cands.append((a_pos, b_pos, b_id, score))

    if res_cands:
        if batch_guard is not None:
            res_ok = list(batch_guard("similarity_residual", A_std, B_std,
                                      [x[0] for x in res_cands], [x[1] for x in res_cands]))
        elif guard is not None:
            res_ok = [bool(guard("similarity_residual", A_std, B_std, x[0], x[1])) for x in res_cands]
        else:
            res_ok = [True] * len(res_cands)
        for (a_pos, b_pos, b_id, score), ok in zip(res_cands, res_ok):
            if not ok:
                continue
            _assign(final, A_std, B_std, a_pos, b_pos, b_id, "残余唯一")
            if trace is not None:
                trace.append({"kind": "selected", "a_pos": a_pos, "b_pos": b_pos,
                              "b_id": b_id, "score": score, "reason": "residual_unique"})
            used_a.add(a_pos); used_b.add(b_pos)
            added += 1

    # 备注存在性兜底：A 无实质文本时，只能与**同科类、同专业标签**且同样无实质文本的 B 配对；
    # B 全有关键字（存在性仅单侧）时不凭空选一个。
    # 必须双方互相唯一：A 只有一个候选，且该 B 也只被这一条 A 选中；否则保持 REVIEW，
    # 不按行序/ID 抢先占用。
    existence = {}
    demand = {}
    b_by_key = {}
    for b_pos_v, bid, mkey in zip(b_part_pos, b_part_bid, b_part_keys):
        b_pos = int(b_pos_v)
        if b_pos in used_b or b_has_all[b_pos]:
            continue
        b_by_key.setdefault((mkey, b_subj_col[b_pos], b_prof_col[b_pos]), []).append((b_pos, str(bid)))

    a_all_keys = list(zip(*(A_std[k].to_numpy(dtype=object) for k in keys)))
    ex_pairs = []
    for a_pos_v in a_idx:
        a_pos = int(a_pos_v)
        if not a_req_ok[a_pos]:
            continue
        if a_pos in used_a or str(final.at[a_pos, "status"]) == "MATCH":
            continue
        if a_has_all[a_pos]:
            continue
        bucket = b_by_key.get((a_all_keys[a_pos], a_subj_col[a_pos], a_prof_col[a_pos]), ())
        for b_pos, bid in bucket:
            if b_pos in used_b:
                continue
            ex_pairs.append((a_pos, b_pos, bid))

    if ex_pairs:
        if batch_guard is not None:
            ex_ok = list(batch_guard("similarity_no_text", A_std, B_std,
                                     [x[0] for x in ex_pairs], [x[1] for x in ex_pairs]))
        elif guard is not None:
            ex_ok = [bool(guard("similarity_no_text", A_std, B_std, x[0], x[1])) for x in ex_pairs]
        else:
            ex_ok = [True] * len(ex_pairs)
        for (a_pos, b_pos, bid), ok in zip(ex_pairs, ex_ok):
            if not ok:
                continue
            existence.setdefault(a_pos, []).append({"b_pos": b_pos, "b_id": bid})
            demand[b_pos] = demand.get(b_pos, 0) + 1

    for a_pos, cands in existence.items():
        if a_pos in used_a:
            continue
        if len(cands) > 1:
            scored = [(_tie_key(A_std, B_std, a_pos, c["b_pos"]), c) for c in cands]
            best = max(k for k, _c in scored)
            winners = [c for k, c in scored if k == best]
            if len(winners) != 1:
                continue
            cands = winners
        chosen = cands[0]
        if demand.get(chosen["b_pos"], 0) != 1:
            continue  # 该 B 同时是多条 A 的候选：争用不硬凑
        if chosen["b_pos"] in used_b:
            continue
        _assign(final, A_std, B_std, a_pos, chosen["b_pos"], chosen["b_id"],
                "备注存在性一致")
        if trace is not None:
            trace.append({"kind": "selected", "a_pos": a_pos,
                          "b_pos": chosen["b_pos"], "b_id": chosen["b_id"],
                          "score": 0.0, "reason": "existence"})
        used_a.add(a_pos); used_b.add(chosen["b_pos"])
        added += 1

    return final, added
