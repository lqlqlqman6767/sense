# -*- coding: utf-8 -*-
"""把硬规则接入现有流水线的最小实现（硬规则筛选、U04 明细、v3 字段挂载）。

只做列式计算与对现有 CandidateSet 的筛选/重建；不改变 resolver 的比较语义。
"""
import numpy as np
import pandas as pd
from collections import Counter, defaultdict

import config
import hard_rules as hr
from candidate import CandidateSet


def _series(raw_frame, column, func):
    if column not in raw_frame.columns:
        return pd.Series([None] * len(raw_frame), index=raw_frame.index, dtype=object)
    return raw_frame[column].map(func)


def attach_fields(A_std, B_std, A_raw, B_raw, A_scope_raw):
    """给 A_std/B_std 挂上 prof_set 与 batch_nature（按位置对齐）。"""
    A_std = A_std.copy()
    B_std = B_std.copy()
    a_src = A_scope_raw if A_scope_raw is not None else A_raw
    A_std["prof_set"] = [s if isinstance(s, frozenset) else frozenset()
                         for s in _series(a_src, config.A_PROF_COLUMN, hr.prof_set).to_numpy()]
    A_std["batch_nature"] = list(_series(a_src, config.A_BATCH_NATURE_COLUMN, hr.batch_nature_a).to_numpy())
    B_std["prof_set"] = [s if isinstance(s, frozenset) else frozenset()
                         for s in _series(B_raw, config.B_PROF_COLUMN, hr.prof_set).to_numpy()]
    B_std["batch_nature"] = list(_series(B_raw, config.B_BATCH_NATURE_COLUMN, hr.batch_nature_b).to_numpy())
    # 按专业标签归并特定预科的内部匹配专业名称主体（不修改展示/输出的原始专业名称）
    for frame in (A_std, B_std):
        if "major_base" in frame.columns and "prof_set" in frame.columns:
            frame["major_base"] = [
                hr.map_major_base_by_prof(mb, ps)
                for mb, ps in zip(frame["major_base"].to_numpy(dtype=object),
                                  frame["prof_set"].to_numpy(dtype=object))
            ]
    # A 的批次列默认不参与匹配：清空批次相关标准字段，征集标记恒为否
    for col, val in (("collect", False), ("batch_name", None), ("batch_body", None),
                     ("batch_remark", None), ("early", None), ("segment", None),
                     ("batch_order", None), ("batch_name_std", None), ("batch_check", None)):
        if col in A_std.columns:
            A_std[col] = val
    # A 的层次改读“专业层次”（先替换“高职本科”为“本科”）
    if config.A_LAYER_COLUMN in a_src.columns:
        from normalizer import layer_from_column, norm_text

        def _a_layer(v):
            t = norm_text(v)
            if t is None:
                return None
            return layer_from_column(t.replace("高职本科", "本科"))

        A_std["layer"] = list(_series(a_src, config.A_LAYER_COLUMN, _a_layer).to_numpy())
    else:
        A_std["layer"] = None
    # 计划标签停用（本规格删除）
    for frame in (A_std, B_std):
        if "plan_text" in frame.columns:
            frame["plan_text"] = None
        if "plan_mask" in frame.columns:
            frame["plan_mask"] = 0
    return A_std, B_std


def filter_edges(A_std, B_std, cs, collect=None):
    """按硬规则过滤候选边，重建 CandidateSet（位置不变）。

    注：“是否征集”硬隔离已由候选召回四键 (school_id, province, major_base, collect)
    提前完成，此处不再重复淘汰；conflict_check.check_pairs 另保留显式兜底校验。

    collect 不为 None 时写入：
      evaluated: {a_pos: 评估候选数}
      rejected:  {a_pos: [(b_id, (冲突字段,...)), ...]}
      rule_counts: {规则: 淘汰候选对数}
    """
    edges = cs.edges
    if collect is not None:
        collect.setdefault("evaluated", Counter())
        collect.setdefault("rejected", defaultdict(list))
        collect.setdefault("rule_counts", Counter())
    if len(edges) == 0:
        return cs
    a = A_std[["prof_set", "batch_nature"]].to_numpy(dtype=object)
    b = B_std[["prof_set", "batch_nature"]].to_numpy(dtype=object)
    keep = []
    for ap, bp, bid in zip(edges["a_pos"].to_numpy(), edges["b_pos"].to_numpy(),
                           edges["b_id"].to_numpy()):
        a_prof, a_batch = a[int(ap), 0], a[int(ap), 1]
        b_prof, b_batch = b[int(bp), 0], b[int(bp), 1]
        cat = hr.prof_category(a_prof, b_prof)
        if collect is not None:
            collect["evaluated"][int(ap)] += 1
        fields = []
        if cat == "eliminate":
            fields.append("专业标签")
        if hr.batch_conflict(a_batch, b_batch):
            fields.append("批次性质")
        if fields:
            keep.append(False)
            if collect is not None:
                collect["rejected"][int(ap)].append((str(bid), tuple(fields)))
                for name in fields:
                    collect["rule_counts"][name] += 1
        else:
            keep.append(True)
    edges = edges[np.array(keep, dtype=bool)].reset_index(drop=True)
    cand_pos = np.unique(edges["a_pos"].to_numpy(dtype=np.int64)) if len(edges) else np.empty(0, dtype=np.int64)
    # 必需字段齐全的 A 中，没有候选的作为 U01
    a_pos = A_std["a_pos"].to_numpy(dtype=np.int64)
    req_ok = (A_std["school_id"].notna() & A_std["province"].notna()
              & A_std["major_name"].notna() & A_std["major_base"].notna()).to_numpy()
    ok_pos = a_pos[req_ok]
    empty_pos = ok_pos[~np.isin(ok_pos, cand_pos)]
    return CandidateSet(edges=edges, u05_pos=cs.u05_pos, u05_missing=cs.u05_missing,
                        empty_pos=empty_pos, cand_pos=cand_pos)


def apply_u04(final, rec, cs, limit=None):
    """按 Requirement 5 第 3、6 条补写 U04：评估候选 >0 且存活候选为 0 且非 MATCH。"""
    if not rec:
        return final
    limit = config.U04_B_ID_LIMIT if limit is None else limit
    final = final.copy()
    for col in ("status", "bi", "rule", "level", "reason", "reason_detail", "assignable", "risk"):
        if col in final.columns:
            final[col] = final[col].astype(object)
    survivors = Counter(cs.edges["a_pos"].tolist()) if len(cs.edges) else Counter()
    for a_pos, total in rec.get("evaluated", {}).items():
        if total <= 0 or survivors.get(a_pos, 0) > 0:
            continue
        if final.at[a_pos, "status"] == "MATCH":
            continue
        rejected = rec.get("rejected", {}).get(a_pos, [])
        final.at[a_pos, "status"] = "UNMATCH"
        final.at[a_pos, "bi"] = None
        final.at[a_pos, "rule"] = None
        final.at[a_pos, "level"] = None
        final.at[a_pos, "reason"] = "U04"
        final.at[a_pos, "reason_detail"] = _u04_text(rejected, total, limit)
        final.at[a_pos, "assignable"] = False
    return final


def _u04_text(rejected, total, limit):
    fields = []
    for _bid, names in rejected:
        for name in names:
            if name not in fields:
                fields.append(name)
    bids = sorted({bid for bid, _names in rejected})
    shown = bids[:limit]
    tail = "" if len(bids) <= limit else f"（共 {len(bids)} 个）"
    return (f"被淘汰候选 {total} 个；冲突字段：{'|'.join(fields)}；"
            f"B_ID：{','.join(shown)}{tail}")
