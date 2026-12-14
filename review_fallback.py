# -*- coding: utf-8 -*-
"""REVIEW U03 的保守补救：只在未用同主体 B 且竞争 A 有唯一字段时，转 WEAK。"""
import re
from collections import defaultdict

import numpy as np
import pandas as pd

import config
import conflict_check
import normalizer as nz

B_ID_RE = re.compile(r"B_\d{8}")
A_ROWS_RE = re.compile(r"A_ROWS=([0-9,]+)")
NOISE_RE = re.compile(
    r"(元|年|校区|办学地点|地址|电话|网址|邮编|语种|口试|选科要求|色盲|色弱|体检|面试|"
    r"政治考察|公办|民办|普通类|普通组|校本部|计划|人数|学费|住宿|非定向|定向|只招|"
    r"不招|男|女|身高|视力|科类|批次)"
)


def _parts(x):
    base_name, ps = nz.split_major_name(x)
    return [p for p in ps if p and len(p) >= 2 and not NOISE_RE.search(p)
            and not re.fullmatch(r"[0-9.]+", p)]


def _txt(x):
    if x is None or (isinstance(x, float) and x != x):
        return ""
    return str(x).strip()


_FIELD_ORDER = ("group", "code", "subject", "layer", "tag", "name_tag", "remark")
_FIELD_RANK = {name: rank for rank, name in enumerate(_FIELD_ORDER)}


def _unique_a(competitors, b, b_remark=""):
    """返回 (A_std 行, 字段名) 或 (None, "")。"""
    if not competitors:
        return None, ""
    b_group = _txt(b.get("major_group"))
    b_code = _txt(b.get("major_code"))
    b_subject = _txt(b.get("subject"))
    b_layer = _txt(b.get("layer"))
    b_tag = int(b.get("remark_mask") or 0)
    b_name_tag = int(b.get("major_name_mask") or 0)
    b_parts = _parts(b_remark)

    def hits(field):
        out = []
        for a in competitors:
            if field == "group" and b_group and _txt(a.get("major_group")) == b_group:
                out.append(a)
            elif field == "code" and b_code and _txt(a.get("major_code")) == b_code:
                out.append(a)
            elif field == "subject" and b_subject and _txt(a.get("subject")) == b_subject:
                out.append(a)
            elif field == "layer" and b_layer and _txt(a.get("layer")) == b_layer:
                out.append(a)
            elif field == "tag" and b_tag and (int(a.get("remark_mask") or 0) & b_tag):
                out.append(a)
            elif field == "name_tag" and b_name_tag and (int(a.get("major_name_mask") or 0) & b_name_tag):
                out.append(a)
            elif field == "remark" and b_parts:
                ap = _parts(a.get("_remark", ""))
                if any(any(p in q or q in p for q in b_parts) for p in ap):
                    out.append(a)
        return out

    for field in _FIELD_ORDER:
        hs = hits(field)
        if len(hs) == 1:
            return hs[0], field
    return None, ""


def _valid_key(school_id, province, major_base):
    return (
        school_id is not None and not (isinstance(school_id, float) and school_id != school_id)
        and province is not None and not (isinstance(province, float) and province != province)
        and major_base is not None and not (isinstance(major_base, float) and major_base != major_base)
    )


def apply_review_fallback(final, A_std, B_std, A_raw=None, B_raw=None, guard=None):
    """把可双向唯一确定的 U03 补救为 WEAK；多 A 争用或多空闲 B 并列时保持 REVIEW。

    关键约束：
    1. 竞争者池必须覆盖同四键组内全部未匹配 REVIEW A（不再因 A_ROWS 为空退化成仅当前 A）；
    2. 仅保留通过 guard（硬规则）校验的合法 (A, B) 候选；
    3. 同一 A 若同时被多条空闲 B 以相同最高优先级字段命中，拒绝按表格行序盲选。
    """
    if guard is None:
        guard = conflict_check.default_guard
    if final.empty or B_std.empty:
        return final, 0

    out = final.copy()
    u03_mask = out["status"].eq("REVIEW") & out["reason"].eq("U03")
    if not u03_mask.any():
        return out, 0

    A_std = A_std.copy()
    B_std = B_std.copy()
    a_rem_col = next(
        (c for c in (config.A_COLUMNS.get("remark_major", "专业备注"), "major_remark")
         if A_raw is not None and c in A_raw.columns),
        None,
    )
    if a_rem_col is not None:
        if len(A_raw) == len(A_std):
            A_std["_remark"] = A_raw[a_rem_col].reset_index(drop=True)
        elif "a_row" in A_raw.columns:
            rem = {int(r["a_row"]): r[a_rem_col] for _, r in A_raw.iterrows()}
            A_std["_remark"] = A_std["a_row"].map(lambda x: rem.get(int(x), "") if pd.notna(x) else "")
        else:
            A_std["_remark"] = ""
    else:
        A_std["_remark"] = ""
    b_rem_col = next(
        (c for c in (config.B_COLUMNS.get("remark_major", "关键字"), "专业备注")
         if B_raw is not None and c in B_raw.columns),
        None,
    )
    if B_raw is not None and "b_id" in B_raw.columns and b_rem_col is not None:
        rem_b = {str(r["b_id"]): r[b_rem_col] for _, r in B_raw.iterrows()}
        B_std["_remark"] = B_std["b_id"].map(lambda x: rem_b.get(str(x), ""))
    else:
        B_std["_remark"] = ""

    used = set(out.loc[out["status"].eq("MATCH"), "bi"].dropna().astype(str))
    a_out_idx = {int(r["a_pos"]): idx for idx, r in out.iterrows()}

    # 仅收集存在 U03 的四键分组，以及这些分组内的全部未匹配 REVIEW A
    u03_keys = set()
    u03_eligible = set()       # 可被本阶段转 MATCH 的 a_pos（U03 本身及其 A_ROWS 中的 REVIEW 竞争者）
    a_row_to_pos = {}
    for _, row in out[out["status"].eq("REVIEW")].iterrows():
        ap = int(row["a_pos"])
        a = A_std.iloc[ap]
        if pd.notna(a.get("a_row")):
            a_row_to_pos[int(a["a_row"])] = ap

    for _, row in out[u03_mask].iterrows():
        ap = int(row["a_pos"])
        a = A_std.iloc[ap]
        if not _valid_key(a.get("school_id"), a.get("province"), a.get("major_base")):
            continue
        key = (a["school_id"], a["province"], a["major_base"], bool(a.get("collect", False)))
        u03_keys.add(key)
        u03_eligible.add(ap)
        detail = _txt(row.get("reason_detail"))
        for grp_rows in A_ROWS_RE.findall(detail):
            for x in grp_rows.split(","):
                if x and int(x) in a_row_to_pos:
                    u03_eligible.add(a_row_to_pos[int(x)])

    if not u03_keys:
        return out, 0

    group_review_a = defaultdict(list)
    for _, row in out[out["status"].eq("REVIEW")].iterrows():
        ap = int(row["a_pos"])
        a = A_std.iloc[ap]
        if not _valid_key(a.get("school_id"), a.get("province"), a.get("major_base")):
            continue
        key = (a["school_id"], a["province"], a["major_base"], bool(a.get("collect", False)))
        if key in u03_keys:
            group_review_a[key].append((ap, a))

    b_key = defaultdict(list)
    for bp_idx, r in B_std.iterrows():
        if str(r["b_id"]) in used:
            continue
        if not _valid_key(r.get("school_id"), r.get("province"), r.get("major_base")):
            continue
        key = (r["school_id"], r["province"], r["major_base"], bool(r.get("collect", False)))
        if key in u03_keys:
            bp = int(r["b_pos"]) if "b_pos" in r and pd.notna(r["b_pos"]) else int(bp_idx)
            b_key[key].append((bp, r))

    # 预先批量完成全部 (A, B) 候选对的硬规则校验
    all_pairs = []
    for key in u03_keys:
        a_list = group_review_a.get(key, [])
        b_list = b_key.get(key, [])
        if not a_list or not b_list:
            continue
        for ap, _a in a_list:
            for bp, _b in b_list:
                all_pairs.append((ap, bp))
    if not all_pairs:
        return out, 0

    legal_pairs = set()
    if guard is conflict_check.default_guard:
        checks = conflict_check.check_pairs(
            A_std, B_std,
            [p[0] for p in all_pairs],
            [p[1] for p in all_pairs],
            scope="standard",
        )
        for pair, ck in zip(all_pairs, checks):
            if ck.ok:
                legal_pairs.add(pair)
    elif guard is not None:
        for ap, bp in all_pairs:
            if guard("review_fallback", A_std, B_std, ap, bp):
                legal_pairs.add((ap, bp))
    else:
        legal_pairs.update(all_pairs)

    changed = 0
    for key in sorted(u03_keys, key=lambda k: tuple(str(x) for x in k)):
        a_list = group_review_a.get(key, [])
        b_list = b_key.get(key, [])
        if not a_list or not b_list:
            continue

        # 按组内全部合法未匹配 A 评估每条空闲 B；再检查每个 A 是否只被唯一最佳 B 命中
        hits_by_a = defaultdict(list)
        for bp, b in b_list:
            legal_a = [a for ap, a in a_list if (ap, bp) in legal_pairs]
            if not legal_a:
                continue
            target_a, field = _unique_a(legal_a, b, b.get("_remark", ""))
            if target_a is None:
                continue
            target_pos = int(target_a["a_pos"])
            if target_pos not in u03_eligible:
                continue
            hits_by_a[target_pos].append((_FIELD_RANK[field], field, bp, b))

        for target_pos, b_hits in sorted(hits_by_a.items()):
            best_rank = min(h[0] for h in b_hits)
            best_hits = [h for h in b_hits if h[0] == best_rank]
            if len(best_hits) != 1:
                # 同一 A 对多条空闲 B 在同等最优字段上并列：绝不按行序盲选
                continue
            _rank, field, bp, b = best_hits[0]
            bid = str(b["b_id"])
            if bid in used:
                continue
            i = a_out_idx.get(target_pos)
            if i is None or out.at[i, "status"] == "MATCH":
                continue
            out.at[i, "status"] = "MATCH"
            out.at[i, "bi"] = b["b_id"]
            out.at[i, "rule"] = "R501"
            out.at[i, "level"] = "WEAK"
            out.at[i, "reason"] = None
            out.at[i, "reason_detail"] = f"U03补救：{field}唯一选中A"
            out.at[i, "risk"] = ("辅助证据消歧", "弱匹配补救")
            out.at[i, "assignable"] = True
            out.at[i, "fallback"] = True
            used.add(bid)
            changed += 1

    return out, changed
