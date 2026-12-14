# -*- coding: utf-8 -*-
"""招生计划 A 与 官网 B 匹配系统：主程序入口。

* ``run_matching``：纯内存核心流程（6 个阶段，不做任何文件 I/O），测试直接调用。
* Output_Writer：``build_sheet_a`` / ``build_sheet_b`` / ``build_sheet_match`` /
  ``write_output`` / ``write_keyword_report`` / ``print_stats`` / ``print_unmatched_remarks``。
* ``main``：I/O 编排；所有致命检查都在写文件之前完成，最外层统一捕获 MatchingError。

输出为单个 Excel，含 3 个 sheet：
* ``ASHEET``（招生计划表）：A_scope 原始字段 + 判定结果列。
* ``BSHEET``（官网数据表）：B 表全部原始数据（不裁剪行）+ b_id + 匹配状态。
* ``匹配表``：只含 status=MATCH 的记录，A 字段加 ``_A`` 后缀、B 字段加 ``_B`` 后缀，
  判定结果列不加后缀。
* 另写 ``output/备注关键词候选.csv`` 作为维护人员逐步补充关键词的诊断文件。
"""

import math
import numbers
import os
import sys
import time
import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

import config
import conflict_check
import diagnostics
import hard_rules as hr
import hard_rules_pipeline as hrp
import loader
import normalizer
import plan_tags
import resolver
import similarity_fallback
import unique_claim
from assign import assign_scores
from candidate import build_candidates
from errors import FatalDataError, MatchingError, OutputWriteError
from global_check import allocate
from index import build_index
from resolver import bulk_unmatched, resolve_candidates
from review_fallback import apply_review_fallback
from review_second import apply_second_pass
from last_pair import apply_last_pair

# 6 个阶段，按顺序（Req 12.5）
STAGE_NAMES = ("标准化", "索引构建", "候选召回", "候选判断", "全局唯一检查", "赋分")
STATUSES = ("MATCH", "REVIEW", "UNMATCH")
LEVELS = ("STRONG", "NORMAL", "WEAK")
# 判定结果列（ASHEET 与 匹配表 共用，不加 _A/_B 后缀）
JUDGMENT_COLUMNS = (
    "match_status", "match_rule", "match_level", "match_level_cn",
    "reason", "reason_desc", "risk",
)
# ASHEET 精简输出列（顺序即用户要求）
A_OUTPUT_COLUMNS = (
    "生源地", "批次", "科类", "院校代码", "院校名称", "专业组代码",
    "专业组备注", "专业代码", "专业名称", "专业备注", "专业层次",
    "专业标签", "A计划标签", "计划人数", "编号", "match_status", "match_rule", "match_level_cn",
    "reason_desc", "risk",
)
FINAL_COLUMNS = (
    "a_pos", "a_row", "status", "bi", "rule", "level", "reason", "risk",
    "reason_detail", "assignable", "fallback",
)
UNMATCHED_REMARK_TOP = 50

# BSHEET 匹配状态文案
B_STATUS_MATCHED = "已匹配"
B_STATUS_UNMATCHED = "未匹配"
B_STATUS_MISSING_REQUIRED = "未参与匹配(必需字段缺失)"

# B 表输出不展示的维护字段
B_DROP_COLUMNS = ("人工修正", "整理状态", "来源类型", "首次抓取时间", "更新时间")

SHEET_NAME_A = "ASHEET"
SHEET_NAME_B = "BSHEET"
SHEET_NAME_MATCH = "匹配表"


# ============================================================
# 阶段计时
# ============================================================


class _StageInfo:
    """stage 上下文里可在进入后再设置的行数。"""

    def __init__(self, rows):
        self.rows = rows


@contextmanager
def stage(name, rows=None, seconds=None):
    """打印 ``[阶段] 名称 | 行数=… | 耗时=…s``；成功结束时把耗时记入 ``seconds``。"""
    info = _StageInfo(rows)
    t = time.perf_counter()
    yield info
    elapsed = time.perf_counter() - t
    if seconds is not None:
        seconds[name] = elapsed
    print(f"[阶段] {name} | 行数={info.rows} | 耗时={elapsed:.2f}s")


# ============================================================
# 结果结构
# ============================================================


@dataclass
class MatchOutcome:
    A_raw_rows: int = 0
    A_scope_raw: Optional[pd.DataFrame] = None
    # O02：原始展示视图（原始表头/原值/原类型）
    A_display: Optional[pd.DataFrame] = None
    B_display: Optional[pd.DataFrame] = None
    A_std: Optional[pd.DataFrame] = None
    B_std: Optional[pd.DataFrame] = None
    final: Optional[pd.DataFrame] = None
    # B 全量原始数据（check_columns 之后、filter_b 之前），含生成的 b_id 列
    B_all_raw: Optional[pd.DataFrame] = None
    # 每条 B 全量记录的过滤原因（""=通过过滤），与 B_all_raw 索引对齐
    b_filter_reasons: Optional[pd.Series] = None
    # B_std 中 school_id/province/major_name 任一缺失的 b_id 集合（必需字段缺失，未入索引）
    b_missing_required_ids: frozenset = field(default_factory=frozenset)
    sheet_a: Optional[pd.DataFrame] = None
    sheet_b: Optional[pd.DataFrame] = None
    sheet_match: Optional[pd.DataFrame] = None
    A_plan_text: Optional[pd.Series] = None
    B_plan_text_by_id: dict = field(default_factory=dict)
    b_filter_report: object = None
    normalize_reports: dict = field(default_factory=dict)
    scope_report: object = None
    index_excluded: int = 0
    allocation_stats: object = None
    stage_seconds: dict = field(default_factory=dict)
    b_remark_raw_counts: Counter = field(default_factory=Counter)


# ============================================================
# 核心流程（纯内存）
# ============================================================


def _empty_tuples(n):
    arr = np.empty(n, dtype=object)
    for i in range(n):
        arr[i] = ()
    return arr


def _missing_detail(missing):
    """U05 明细：MISSING=缺失字段中文名；按唯一元组缓存，避免重复拼接。"""
    cache = {}
    out = np.empty(len(missing), dtype=object)
    for i, t in enumerate(missing):
        t = tuple(t)
        if t not in cache:
            cache[t] = ("MISSING=" + ",".join(config.FIELD_LABELS.get(f, f) for f in t)) if t else ""
        out[i] = cache[t]
    return out


def _build_final(A_std, results, bulk):
    """把 Global_Checker 输出与 U05/U01 批量结果按 A_scope 位置合并为 final。"""
    n = len(A_std)
    cand = pd.DataFrame({
        "a_pos": [r.a_pos for r in results],
        "a_row": [r.a_row for r in results],
        "status": [r.status for r in results],
        "bi": [r.bi for r in results],
        "rule": [r.rule for r in results],
        "level": [r.level for r in results],
        "reason": [r.reason for r in results],
        "risk": pd.Series([tuple(r.risk) for r in results], dtype=object),
        "reason_detail": [r.reason_detail for r in results],
        "assignable": [bool(r.assignable) for r in results],
        "fallback": [bool(r.fallback) for r in results],
    }, columns=list(FINAL_COLUMNS))

    m = len(bulk)
    none_col = np.full(m, None, dtype=object)
    bulk_df = pd.DataFrame({
        "a_pos": bulk["a_pos"].to_numpy(dtype=np.int64),
        "a_row": bulk["a_row"].to_numpy(dtype=np.int64),
        "status": bulk["status"].to_numpy(dtype=object),
        "bi": none_col, "rule": none_col, "level": none_col,
        "reason": bulk["reason"].to_numpy(dtype=object),
        "risk": pd.Series(_empty_tuples(m), dtype=object),
        "reason_detail": _missing_detail(bulk["missing"].tolist()),
        "assignable": np.zeros(m, dtype=bool),
        "fallback": np.zeros(m, dtype=bool),
    }, columns=list(FINAL_COLUMNS))

    final = pd.concat([cand, bulk_df], ignore_index=True)
    final = final.sort_values("a_pos", kind="stable").reset_index(drop=True)
    assert len(final) == n and (final["a_pos"].to_numpy() == np.arange(n)).all(), \
        "最终结果必须覆盖 A_scope 每个位置恰好一次"
    return final


def _reassign_released_by_similarity(final, A_std, B_std, guard=None):
    """冲突释放重配：把 U03（B 资源冲突）的 A 放回池子，与同组 B 按备注相似度重配。

    规则：
    - 只处理 reason=U03 的 A（被冲突挡住的那些）；正常匹配不动。
    - 优先拿空闲 B；若目标 B 已被占用，且本 A 与它的相似度**严格更高**，则接替，
      原持有者被释放后继续参与（可再去争别的 B）。
    - 相似度 0 不配；同分不按行号/ID 破。
    - 全轮按相似度从高到低处理，受 guard（硬规则）约束，保持严格一对一。
    """
    keys = ["school_id", "province", "major_base", "collect"]
    status = final["status"].tolist()
    bi_col = final["bi"].tolist()
    rule_col = final["rule"].tolist()
    level_col = final["level"].tolist()
    reason_col = final["reason"].tolist()
    detail_col = final["reason_detail"].tolist()
    risk_col = final["risk"].tolist()
    assign_col = final["assignable"].tolist()
    a_rows = final["a_row"].tolist()

    b_ids = [str(x) for x in B_std["b_id"].tolist()]
    b_by_key = {}
    for j, bg in enumerate(zip(*(B_std[k].to_numpy(dtype=object) for k in keys))):
        b_by_key.setdefault(bg, []).append(j)
    a_keys_all = list(zip(*(A_std[k].to_numpy(dtype=object) for k in keys)))
    a_texts = similarity_fallback._frame_texts(A_std)
    b_texts = similarity_fallback._frame_texts(B_std)

    owners = {}
    for i, (st, bi) in enumerate(zip(status, bi_col)):
        if st == "MATCH" and bi is not None:
            owners[str(bi)] = i

    def _sim(i, j):
        return similarity_fallback.similarity_score(a_texts[i], b_texts[j])

    def _stats(i, j):
        return similarity_fallback.match_stats(a_texts[i], b_texts[j])

    def _txt(v):
        if v is None:
            return ""
        try:
            if v != v:          # NaN
                return ""
        except Exception:       # noqa: BLE001
            return ""
        return str(v).strip()

    def _evidence_parts(i, j):
        """返回 (结构证据分, 总证据分=结构+相似度, 专业标签偏好档位)。

        严格遵守“双方都有且一致才加分，一方缺失或双方均空不加分”：
        科类 8，专业组 4，批次性质 4，标签（双方均有且等集 6 / 子集 4；均空或单侧空均为 0），
        性别 1，关键词共同命中每个 2，备注相似度按原值（0–1）计入。
        prof_pref 仅在 B 覆盖度或局部命中相同时作为次级平局保护，绝不压过相似度/覆盖度。
        """
        a, b = A_std.iloc[i], B_std.iloc[j]
        base = 0.0
        for col, w in (("subject", 8.0), ("major_group", 4.0), ("batch_nature", 4.0)):
            va, vb = _txt(a.get(col)), _txt(b.get(col))
            if va and vb and va == vb:
                base += w
        pa, pb = a.get("prof_set"), b.get("prof_set")
        cat = hr.prof_category(pa, pb)
        pp = hr.prof_pref(pa, pb)
        if cat == "consistent":
            base += 6.0 if pa == pb else 4.0
        ga, gb = _txt(a.get("gender")), _txt(b.get("gender"))
        if ga and gb and ga == gb:
            base += 1.0
        ka = int(a.get("keyword_mask", 0) or 0)
        kb = int(b.get("keyword_mask", 0) or 0)
        base += 2.0 * (ka & kb).bit_count()
        sc = _sim(i, j)
        return round(base, 6), round(base + sc, 6), pp

    def _evidence(i, j):
        return _evidence_parts(i, j)[1]

    # 只给“被冲突挡住”的 A（U03）做重配，但竞争校验需看到同组内**全部未匹配 A**
    # （含 U02），避免低分 U03 抢走同组高分 U02 的空闲 B 或把未区分实质相似度的 B 错配出去。
    movers = [i for i in range(len(final))
              if status[i] != "MATCH" and str(reason_col[i]) == "U03"]
    if not movers:
        return final, 0

    mover_set = set(movers)
    mover_keys = {a_keys_all[i] for i in movers}
    # 收集相关分组内的全部未匹配 A（含 U02/U03），统一过一次批量冲突检查
    pool_a = [i for i in range(len(final))
              if status[i] != "MATCH" and a_keys_all[i] in mover_keys]
    raw_cands = []
    for i in pool_a:
        for j in b_by_key.get(a_keys_all[i], ()):
            sc, cov, mkey = _stats(i, j)
            if sc > 0:
                raw_cands.append((i, j, sc, cov, mkey))
    if not raw_cands:
        return final, 0

    checks = conflict_check.check_pairs(
        A_std, B_std, [x[0] for x in raw_cands], [x[1] for x in raw_cands], scope="standard")
    edges = []           # 仅 U03 mover 的可配边
    all_by_b = {}        # 每个 B 上全部未匹配 A（含 U02）的合法候选边，用于竞争拦截
    mover_by_a = {}      # 每个 U03 mover 的候选 B 文本，用于 1 对多防伪
    for (i, j, sc, cov, mkey), c in zip(raw_cands, checks):
        if not c.ok:
            continue
        if guard is not None and not guard("release", A_std, B_std, i, j):
            continue
        base_pts, pts, pp = _evidence_parts(i, j)
        toks = frozenset(k for k, _ in mkey)
        rec = (pts, base_pts, pp, sc, cov, toks, i, j)
        all_by_b.setdefault(j, []).append(rec)
        if i in mover_set:
            edges.append(rec)
            mover_by_a.setdefault(i, []).append((base_pts, b_texts[j]))
    if not edges:
        return final, 0

    # 若 U03 mover 在同一结构分下对多条 B 构成 1 对多/局部泛词伪破平，则不配
    ambig_a = set()
    for i, b_list in mover_by_a.items():
        if len(b_list) >= 2:
            top_base = max(b for b, _ in b_list)
            same_b_texts = [t for b, t in b_list if b == top_base]
            if len(same_b_texts) >= 2 and similarity_fallback.has_multi_b_tie(a_texts[i], same_b_texts):
                ambig_a.add(i)
    edges = [e for e in edges if e[6] not in ambig_a]
    edges.sort(key=lambda x: (-x[0], -x[2], -x[3], x[6], x[7]))

    added = 0
    assigned = set()
    blocked = set()
    while True:
        pick = None
        for pts, base_pts, pp, sc, cov, toks, i, j in edges:
            if j in blocked:
                continue
            if i in assigned or status[i] == "MATCH":
                continue
            bid = b_ids[j]
            owner = owners.get(bid)
            # 检查同组全部未匹配 A（含 U02）对同一 B 的竞争：
            # 1) 存在其他未匹配 A 证据分 >= 本 A，或相似度严格更高；
            # 2) 本 A 仅部分覆盖 B (cov < 1.0) 且存在其他未匹配 A 命中严格更多 B token，
            #    或命中相同局部 token 子集且 (结构分, 标签偏好) 不弱于本 A。
            has_rival = False
            for r_pts, r_base, r_pp, r_sc, _r_cov, r_toks, ri, _rj in all_by_b.get(j, ()):
                if ri == i or ri in assigned or status[ri] == "MATCH":
                    continue
                if r_pts >= pts or r_sc > sc:
                    has_rival = True
                    break
                if cov < 1.0 and toks <= r_toks:
                    if len(r_toks) > len(toks) or (r_base, r_pp) >= (base_pts, pp):
                        has_rival = True
                        break
            if has_rival:
                blocked.add(j)
                continue
            if owner is None:
                pick = (pts, sc, i, j, None)
                break
            if owner == i:
                continue
            owner_base, owner_pts, owner_pp = _evidence_parts(owner, j)
            owner_sc, owner_cov, owner_mkey = _stats(owner, j)
            owner_toks = frozenset(k for k, _ in owner_mkey)
            # 顶替原持有者必须同时满足：
            # 1) 总证据分更高、相似度严格更高、B 覆盖度不降低；
            # 2) 若 B 覆盖度相同（如双方都 100% 命中 B），标签更差方（如预科班 one_empty）
            #    不得凭短文本顶掉标签更优方（如普通班 both_empty）；
            # 3) 若仅部分覆盖 B 且命中 token 为原持有者子集（未覆盖新内容），不得顶替。
            if cov == owner_cov and pp < owner_pp:
                continue
            if cov < 1.0 and toks <= owner_toks and (base_pts, pp) <= (owner_base, owner_pp):
                blocked.add(j)
                continue
            if pts > owner_pts and sc > owner_sc and cov >= owner_cov:
                pick = (pts, sc, i, j, owner)
                break
            if pts == owner_pts:
                # 与现持有者证据相同：不配
                blocked.add(j)
        if pick is None:
            break
        pts, sc, i, j, owner = pick
        picked_bid = b_ids[j]
        if owner is not None:
            # 释放原持有者
            status[owner] = "REVIEW"
            bi_col[owner] = None
            rule_col[owner] = None
            level_col[owner] = None
            reason_col[owner] = "U03"
            # 保留冲突上下文（哪条 B、和谁争），不要写成无竞争者信息的句子，
            # 否则后续 REVIEW 补救会把它当成“组内唯一 A”而乱配。
            detail_col[owner] = (f"{config.U03_MARK};B_ID={picked_bid};"
                                 f"A_ROWS={int(a_rows[owner])},{int(a_rows[i])}")
            risk_col[owner] = ()
            assign_col[owner] = False
            owners.pop(picked_bid, None)
            assigned.discard(owner)
        status[i] = "MATCH"
        bi_col[i] = picked_bid
        rule_col[i] = config.RULE_SIMILARITY
        level_col[i] = "WEAK"
        reason_col[i] = None
        detail_col[i] = f"冲突释放相似度{sc:.6f}"
        assign_col[i] = True
        owners[picked_bid] = i
        assigned.add(i)
        added += 1

    final = final.copy()
    final["status"] = status
    final["bi"] = bi_col
    final["rule"] = rule_col
    final["level"] = level_col
    final["reason"] = reason_col
    final["reason_detail"] = detail_col
    final["risk"] = risk_col
    final["assignable"] = assign_col
    return final, added


def _final_unique_pair(final, A_std, B_std, guard=None):
    """最终一对一兜底：同一范围（院校/省份/专业主体/征集）里，剩下的 A 与 B
    一对一且硬规则不冲突，就直接配上。

    科类只用于“区分”：
    - 双方都有科类：相同 > 不同（不同本来就被硬规则判冲突，不会成对）
    - 只有一方有科类：按“未知”处理，仍可配
    歧义时优先选科类相同的那一对；仍分不出唯一就不配。
    """
    keys = ("school_id", "province", "major_base", "collect")
    req_keys = list(keys[:3])
    used_b = {str(x) for x in final.loc[final["status"] == "MATCH", "bi"].dropna()}
    status_arr = final["status"].to_numpy(dtype=object)

    a_req_ok = A_std[req_keys].notna().all(axis=1).to_numpy()
    b_req_ok = B_std[req_keys].notna().all(axis=1).to_numpy()
    a_keys = list(zip(*(A_std[x].to_numpy(dtype=object) for x in keys)))
    b_keys = list(zip(*(B_std[x].to_numpy(dtype=object) for x in keys)))
    b_ids_arr = B_std["b_id"].astype(str).to_numpy(dtype=object)
    a_subj = A_std["subject"].to_numpy(dtype=object) if "subject" in A_std.columns else [None] * len(A_std)
    b_subj = B_std["subject"].to_numpy(dtype=object) if "subject" in B_std.columns else [None] * len(B_std)
    a_prof = A_std["prof_set"].to_numpy(dtype=object) if "prof_set" in A_std.columns else [frozenset()] * len(A_std)
    b_prof = B_std["prof_set"].to_numpy(dtype=object) if "prof_set" in B_std.columns else [frozenset()] * len(B_std)

    free_a = {}
    for i in range(len(final)):
        if status_arr[i] == "MATCH" or not a_req_ok[i]:
            continue
        free_a.setdefault(a_keys[i], []).append(i)

    free_b = {}
    for j in range(len(B_std)):
        if b_ids_arr[j] in used_b or not b_req_ok[j]:
            continue
        free_b.setdefault(b_keys[j], []).append(j)

    def _subject_rel(i, j):
        sa, sb = a_subj[i], b_subj[j]
        sa = None if sa is None or (isinstance(sa, float) and sa != sa) or str(sa).strip() == "" else str(sa)
        sb = None if sb is None or (isinstance(sb, float) and sb != sb) or str(sb).strip() == "" else str(sb)
        if sa is None or sb is None:
            return 1          # 一方未知：不比较
        return 2 if sa == sb else 0

    def _pref(i, j):
        """区分依据：专业标签（相同 > 子集 > 都空 > 单侧空）优先，其次科类。"""
        prof = hr.prof_pref(a_prof[i], b_prof[j])
        return (prof, _subject_rel(i, j))

    # 一次性收集全部待检候选对并批量校验硬规则，替代 while 循环内逐对 check_pair
    all_cands = []
    for k, a_list in free_a.items():
        b_list = free_b.get(k, [])
        if not a_list or not b_list:
            continue
        for i in a_list:
            for j in b_list:
                if _subject_rel(i, j) == 0:
                    continue
                all_cands.append((k, i, j))
    if not all_cands:
        return final, 0

    checks = conflict_check.check_pairs(
        A_std, B_std, [x[1] for x in all_cands], [x[2] for x in all_cands], scope="standard")
    group_valid = {}
    for (k, i, j), c in zip(all_cands, checks):
        if not c.ok:
            continue
        if guard is not None and not guard("final_unique_pair", A_std, B_std, i, j):
            continue
        group_valid.setdefault(k, []).append((_pref(i, j), i, j))
    if not group_valid:
        return final, 0

    final = final.copy()
    added = 0
    for k, valid_pairs in group_valid.items():
        a_left = set(free_a[k])
        b_left = set(free_b[k])
        while True:
            pairs = [(pref, i, j) for pref, i, j in valid_pairs if i in a_left and j in b_left]
            if not pairs:
                break
            best = {}
            for pref, i, _j in pairs:
                if i not in best or pref > best[i]:
                    best[i] = pref
            cand = [(pref, i, j) for pref, i, j in pairs if pref == best[i]]
            a_cnt = Counter(x[1] for x in cand)
            b_cnt = Counter(x[2] for x in cand)
            picked = None
            for _pref_v, i, j in cand:
                if a_cnt[i] == 1 and b_cnt[j] == 1:
                    picked = (i, j)
                    break
            if picked is None:
                break
            i, j = picked
            bid = str(b_ids_arr[j])
            final.at[i, "status"] = "MATCH"
            final.at[i, "bi"] = bid
            final.at[i, "rule"] = config.RULE_SIMILARITY
            final.at[i, "level"] = "WEAK"
            final.at[i, "reason"] = None
            final.at[i, "reason_detail"] = "最终一对一"
            final.at[i, "assignable"] = True
            used_b.add(bid)
            a_left.remove(i)
            b_left.remove(j)
            added += 1
    return final, added


def _unmatched_remark_counts(b_report):
    """未命中任何备注标签的原文 -> 出现次数（Req 11.14）。"""
    counts = Counter()
    for (text, hit), n in b_report.remark_hits.items():
        if not hit:
            counts[text] += n
    return counts


def _export_group_diagnostics(A_std, B_std, final, output_dir=None):
    sel = final[(final["status"] == "MATCH") & final["bi"].notna()]
    b_pos = dict(zip(B_std["b_id"], B_std["b_pos"]))
    apos = sel["a_pos"].to_numpy(dtype=np.int64)
    bpos = np.array([b_pos.get(x, -1) for x in sel["bi"]], dtype=np.int64)
    keep = bpos >= 0
    dc = diagnostics.DiagnosticsCollector()
    if keep.any():
        ev = resolver.compare_edges(A_std, B_std, apos[keep], bpos[keep])
        dc.add_edges(apos[keep], np.asarray(sel["bi"], dtype=object)[keep],
                     ev["group_hard_items"], ev["group_weak_items"])
    dc.export_all(Path(output_dir) if output_dir else config.OUTPUT.parent)


def _apply_claim(final, A_std, B_std, res):
    """把 R703 认领对写回 final：MATCH / R703 / 弱匹配；弱类加“专业标签为空”。"""
    added = 0
    final = final.copy()
    for col in ("status", "bi", "rule", "level", "reason", "reason_detail", "assignable", "risk"):
        if col in final.columns:
            final[col] = final[col].astype(object)
    for r in res.pairs.itertuples(index=False):
        a = int(r.a_pos)
        b_idx = int(r.b_pos)
        a_prof = A_std.iloc[a].get("prof_set") if "prof_set" in A_std.columns else None
        b_prof = B_std.iloc[b_idx].get("prof_set") if "prof_set" in B_std.columns else None
        weak = (not a_prof) != (not b_prof)
        final.at[a, "status"] = "MATCH"
        final.at[a, "bi"] = str(r.b_id)
        final.at[a, "rule"] = config.RULE_UNIQUE_CLAIM
        final.at[a, "level"] = "WEAK"
        final.at[a, "reason"] = None
        if weak:
            final.at[a, "reason_detail"] = "专业标签为空"
            risk = list(final.at[a, "risk"]) if final.at[a, "risk"] is not None else []
            if config.RISK_PROF_EMPTY not in risk:
                risk.append(config.RISK_PROF_EMPTY)
            final.at[a, "risk"] = tuple(risk)
        else:
            final.at[a, "reason_detail"] = ()
        final.at[a, "assignable"] = True
        added += 1
    return final, added


def _mark_r705(final, A_std, B_std):
    """v3：专业标签仅一方为空而配上的，规则改记 R705、弱匹配、风险“专业标签单侧为空”。"""
    if "prof_set" not in A_std.columns or "prof_set" not in B_std.columns:
        return final
    bprof = dict(zip(B_std["b_id"], B_std["prof_set"]))
    final = final.copy()
    for col in ("status", "bi", "rule", "level", "reason", "reason_detail", "risk"):
        if col in final.columns:
            final[col] = final[col].astype(object)
    for i in range(len(final)):
        if final.at[i, "status"] != "MATCH":
            continue
        a_prof = A_std.iloc[int(final.at[i, "a_pos"])]["prof_set"]
        b_prof = bprof.get(final.at[i, "bi"])
        if b_prof is None:
            continue
        if (not a_prof) != (not b_prof):
            final.at[i, "rule"] = config.RULE_STAGE2
            final.at[i, "level"] = "WEAK"
            final.at[i, "reason"] = None
            old_detail = final.at[i, "reason_detail"]
            if old_detail is None or (isinstance(old_detail, float) and old_detail != old_detail) \
                    or str(old_detail).strip() == "":
                final.at[i, "reason_detail"] = config.RISK_PROF_EMPTY
            elif config.RISK_PROF_EMPTY not in str(old_detail):
                final.at[i, "reason_detail"] = str(old_detail) + "；" + config.RISK_PROF_EMPTY
            risk = list(final.at[i, "risk"]) if final.at[i, "risk"] is not None else []
            if config.RISK_PROF_EMPTY not in risk:
                risk.append(config.RISK_PROF_EMPTY)
            final.at[i, "risk"] = tuple(risk)
    return final


def run_matching(A_raw, B_kept, a_batch, prov_list, cfg=config, plan_dict=None, remedy_guard=None, output_dir=None):
    """纯内存匹配流程：不做文件 I/O，返回 MatchOutcome。"""
    seconds = {}
    outcome = MatchOutcome(A_raw_rows=len(A_raw), stage_seconds=seconds)

    with stage("标准化", None, seconds) as st:
        legal = normalizer.build_province_legal_sets(a_batch, prov_list)
        B_std, b_report = normalizer.normalize_b(B_kept, legal, plan_dict=plan_dict)
        keys = normalizer.scope_keys(B_std)
        A_scope_raw, scope_report = normalizer.split_scope(A_raw, keys)
        A_std, a_report = normalizer.normalize_a(A_scope_raw, a_batch, legal, scope_report,
                                                 plan_dict=plan_dict)
        A_std, B_std = hrp.attach_fields(A_std, B_std, A_raw, B_kept, A_scope_raw)
        # 专业标签整列为空警告（全表 + 分省检查）
        if len(A_std) and len(B_std):
            a_empty = all(len(s) == 0 for s in A_std["prof_set"].to_numpy())
            b_empty = all(len(s) == 0 for s in B_std["prof_set"].to_numpy())
            if a_empty and not b_empty:
                print(f"[警告] A 表专业标签列（{cfg.A_PROF_COLUMN}）在参与匹配的记录中整列为空")
            elif b_empty and not a_empty:
                print(f"[警告] B 表专业标签列（{cfg.B_PROF_COLUMN}）在参与匹配的记录中整列为空")
            elif not a_empty and not b_empty:
                b_has_by_prov = {}
                for p, s in zip(B_std["province"].to_numpy(dtype=object),
                                B_std["prof_set"].to_numpy(dtype=object)):
                    if p is not None and len(s) > 0:
                        b_has_by_prov[p] = True
                a_has_by_prov = {}
                a_cnt_by_prov = Counter()
                for p, s in zip(A_std["province"].to_numpy(dtype=object),
                                A_std["prof_set"].to_numpy(dtype=object)):
                    if p is not None:
                        a_cnt_by_prov[p] += 1
                        if len(s) > 0:
                            a_has_by_prov[p] = True
                empty_provs = sorted(
                    p for p in a_cnt_by_prov
                    if b_has_by_prov.get(p) and not a_has_by_prov.get(p)
                )
                if empty_provs:
                    desc = "、".join(f"{p}({a_cnt_by_prov[p]}行)" for p in empty_provs)
                    print(f"[警告] 以下省份在本次匹配范围内 A 表专业标签列（{cfg.A_PROF_COLUMN}）全为空"
                          f"（对应 B 侧有标签）：{desc}")
        st.rows = len(A_std)
    outcome.A_scope_raw = A_scope_raw
    outcome.A_std = A_std
    outcome.B_std = B_std
    outcome.scope_report = scope_report
    outcome.normalize_reports = {"A": a_report, "B": b_report}
    outcome.A_plan_text = A_std["plan_text"].reset_index(drop=True)
    outcome.B_plan_text_by_id = dict(zip(B_std["b_id"], B_std["plan_text"]))
    outcome.b_remark_raw_counts = _unmatched_remark_counts(b_report)

    required = ["school_id", "province", "major_name"]
    missing_required = B_std[required[0]].isna() | B_std[required[1]].isna() | B_std[required[2]].isna()
    outcome.b_missing_required_ids = frozenset(B_std.loc[missing_required, "b_id"])

    with stage("索引构建", len(B_std), seconds):
        index = build_index(B_std)
    outcome.index_excluded = index.excluded

    with stage("候选召回", len(A_std), seconds):
        cs = build_candidates(A_std, index, dict(getattr(cfg, "MAJOR_NAME_ALIAS", {}) or {}))
        rec1 = {}
        cs = hrp.filter_edges(A_std, B_std, cs, collect=rec1)

    with stage("候选判断", len(cs.cand_pos), seconds):
        results = resolve_candidates(A_std, B_std, cs)
        bulk = bulk_unmatched(A_std, cs)

    with stage("全局唯一检查", len(A_std), seconds):
        bid_pos = {str(x): j for j, x in enumerate(B_std["b_id"])}
        a_texts_alloc = similarity_fallback._frame_texts(A_std)
        b_texts_alloc = similarity_fallback._frame_texts(B_std)
        sim_cache = {}

        def _alloc_sim(a_pos, b_id):
            """分配阶段的相似度：None=双方没有可比文本；<=0=双方都有文本但无共同点。"""
            key = (int(a_pos), str(b_id))
            if key in sim_cache:
                return sim_cache[key]
            j = bid_pos.get(str(b_id))
            if j is None:
                sim_cache[key] = None
                return None
            at = a_texts_alloc[int(a_pos)]
            bt = b_texts_alloc[int(j)]
            if not similarity_fallback._has_text(at) or not similarity_fallback._has_text(bt):
                sim_cache[key] = None
                return None
            value = similarity_fallback.similarity_score(at, bt)
            sim_cache[key] = value
            return value

        def _alloc_tie(a_pos, b_ids):
            """并列组 1 对多 / 同局部泛词伪破平检测。"""
            at = a_texts_alloc[int(a_pos)]
            bts = [b_texts_alloc[bid_pos[str(b)]] for b in b_ids if str(b) in bid_pos]
            return similarity_fallback.has_multi_b_tie(at, bts)

        finals, alloc_stats = allocate(results, index.frame, sim_fn=_alloc_sim, tie_fn=_alloc_tie)
        final = _build_final(A_std, finals, bulk)
        final, released_count = _reassign_released_by_similarity(
            final, A_std, B_std, guard=remedy_guard)
        print(f"[冲突释放] 相似度重配 {released_count} 条")
        final, fallback_count = apply_review_fallback(
            final, A_std, B_std, A_raw=A_scope_raw, B_raw=B_kept, guard=remedy_guard)
        final, second_count = apply_second_pass(A_std, B_std, final, guard=remedy_guard)
        final, last_count = apply_last_pair(A_std, B_std, final, guard=remedy_guard)
        print(f"[REVIEW补救] 弱匹配 {fallback_count} 条")
        print(f"[二次匹配] {second_count} 条")
        print(f"[末位一对一] {last_count} 条")
        # R703 唯一对唯一（后置，先于 R704）
        r703_added = 0
        if getattr(config, "CLAIM_MODE", "off") in ("dry_run", "on"):
            a_free = final["status"].to_numpy() != "MATCH"
            used = set(final.loc[final["status"] == "MATCH", "bi"].dropna().astype(str))
            b_free = ~B_std["b_id"].isin(used).to_numpy()
            release = frozenset(
                unique_claim.conflict_check.RELEASE_KEY_TO_CLASS[k]
                for k, v in config.CLAIM_RELEASE.items() if v
            )
            res = unique_claim.claim_unique(A_std, B_std, release=release,
                                            a_free=a_free, b_free=b_free)
            if getattr(config, "CLAIM_MODE", "off") == "dry_run":
                path = (Path(output_dir) if output_dir else config.OUTPUT.parent) / "唯一对唯一放行档复核.csv"
                res.pairs.to_csv(path, index=False, encoding="utf-8-sig")
            else:
                final, r703_added = _apply_claim(final, A_std, B_std, res)
            print(f"[R703认领] 候选 {len(res.pairs)} 对，配对 {r703_added} 条")
        # R704 相似度兜底（后置，R703 之后）
        def _sim_batch_guard(stage_name, A, B, a_arr, b_arr):
            oks = [c.ok for c in conflict_check.check_pairs(A, B, a_arr, b_arr, scope="claim")]
            if remedy_guard is None:
                return oks
            return [ok and bool(remedy_guard(stage_name, A, B, int(ap), int(bp)))
                    for ok, ap, bp in zip(oks, a_arr, b_arr)]

        final, r704_added = similarity_fallback.run_fallback(
            A_std, B_std, final, batch_guard=_sim_batch_guard)
        print(f"[R704相似度] {r704_added} 条")
        final, last_pair_added = _final_unique_pair(final, A_std, B_std, guard=remedy_guard)
        print(f"[最终一对一] {last_pair_added} 条")
        final = hrp.apply_u04(final, rec1, cs)
        final = _mark_r705(final, A_std, B_std)
        final = _clear_match_reason(final)
    outcome.allocation_stats = alloc_stats
    outcome.hard_rule_records = {"stage1": rec1}
    outcome.hard_rule_counts = dict(rec1.get("rule_counts", {}))

    with stage("赋分", len(A_std), seconds):
        final = assign_scores(final, B_std)
    outcome.final = final
    outcome.B_kept_raw = B_kept
    _export_group_diagnostics(A_std, B_std, final, output_dir)

    print(f"匹配阶段总耗时: {sum(seconds.values()):.2f}s")
    return outcome


# ============================================================
# Output_Writer
# ============================================================


def _clear_match_reason(final):
    """t24：最终 MATCH 的 reason 清空（U02 等溯源只保留在 reason_detail/reason_desc）。"""
    if final is None or len(final) == 0:
        return final
    final = final.copy()
    final["reason"] = final["reason"].astype(object)
    for i in range(len(final)):
        if final.at[i, "status"] == "MATCH":
            final.at[i, "reason"] = None
    return final


def _mark_match_hits(final, A_std, B_std):
    """K02：MATCH 行按最终获胜 B 补“新字段命中”说明（不猜 UNKNOWN/空值）。"""
    if A_std is None or B_std is None or len(final) == 0:
        return final
    b_pos = dict(zip(B_std["b_id"], B_std["b_pos"]))
    final = final.copy()
    for col in ("reason_detail", "status", "bi"):
        if col in final.columns:
            final[col] = final[col].astype(object)
    for i in range(len(final)):
        if final.at[i, "status"] != "MATCH" or final.at[i, "bi"] is None:
            continue
        bp = b_pos.get(str(final.at[i, "bi"]))
        if bp is None:
            continue
        a = A_std.iloc[int(final.at[i, "a_pos"])]
        b = B_std.iloc[int(bp)]
        parts = []
        ap = a.get("prof_set") if "prof_set" in A_std.columns else None
        bpv = b.get("prof_set") if "prof_set" in B_std.columns else None
        if ap and bpv and ap <= bpv or ap and bpv and bpv <= ap:
            parts.append("专业标签一致")
        ga = a.get("gender") if "gender" in A_std.columns else None
        gb = b.get("gender") if "gender" in B_std.columns else None
        if ga is not None and gb is not None and not pd.isna(ga) and not pd.isna(gb) and str(ga) == str(gb):
            parts.append("性别一致")
        if not parts:
            continue
        old = final.at[i, "reason_detail"]
        old_text = "" if old is None or (isinstance(old, float) and old != old) else str(old)
        add = "；".join(parts)
        if add not in old_text:
            final.at[i, "reason_detail"] = (old_text + "；" + add) if old_text else add
    return final


def _judgment_frame(final):
    """由 final 计算判定结果列（JUDGMENT_COLUMNS），索引与 final 对齐（0..n-1）。"""
    final = final.reset_index(drop=True)
    status = final["status"]
    is_match = status == "MATCH"
    level_cn = final["level"].map(config.LEVEL_CN)
    risk_map = {t: ("|".join(t) or None) for t in set(final["risk"])}
    def _detail_text(value):
        if value is None or (isinstance(value, float) and value != value):
            return ""
        if isinstance(value, (tuple, list)):
            return "；".join(str(v) for v in value)
        return str(value)

    detail = final["reason_detail"].map(_detail_text)
    desc = final["reason"].map(config.REASON_CODES)
    tail = ("；" + detail).where(detail != "", "")
    reason_desc = (desc + tail).where(final["reason"].notna(), detail.where(detail != "", None))
    weak = is_match & detail.str.contains(config.RISK_PROF_EMPTY, regex=False)
    # v3 O01：R705 的 reason_desc 必须明示“专业标签单侧为空”，并保留 _mark_r705 追加的先前说明。
    reason_desc = reason_desc.where(~weak, detail.where(weak, config.RISK_PROF_EMPTY))

    return pd.DataFrame({
        "match_status": status,
        "match_rule": final["rule"].where(final["rule"].notna(), None),
        "match_level": final["level"].where(final["level"].notna(), None),
        "match_level_cn": level_cn.where(is_match, config.NOT_MATCH_CN).fillna(config.NOT_MATCH_CN),
        "reason": final["reason"].where(final["reason"].notna(), None),
        "reason_desc": reason_desc,
        "risk": final["risk"].map(risk_map),
    }, columns=list(JUDGMENT_COLUMNS))


def _province_display(value):
    """A 表省份列：6 位省份 ID -> 省份名称；已是名称或无法识别时保留原值。"""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    name = normalizer.norm_province_id(value)
    return name if name is not None else value


REASON_COLUMNS = ("match_status", "match_rule", "match_level_cn",
                  "reason", "reason_desc", "risk", "B_ID")


def _judgment(outcome):
    return _judgment_frame(outcome.final).reset_index(drop=True)


def _a_original_columns(outcome):
    cols = getattr(outcome, "a_original_columns", None)
    if cols:
        return list(cols)
    return list(outcome.A_scope_raw.columns)


def _display_a_scope(outcome):
    """按 A_scope_raw 保存的原始行位置，从原始展示视图投影（保留原头/原值/类型）。"""
    display = getattr(outcome, "A_display", None)
    if display is None:
        return outcome.A_scope_raw.reset_index(drop=True)
    positions = [int(i) for i in outcome.A_scope_raw.index]
    return display.iloc[positions].reset_index(drop=True)


def _display_b_all(outcome):
    display = getattr(outcome, "B_display", None)
    if display is None:
        return outcome.B_all_raw.reset_index(drop=True)
    return display.reset_index(drop=True)


def _original_name(columns, logical):
    for c in columns:
        if str(c).strip() == logical:
            return c
    return None


def _display_school(value):
    """仅当 norm_text 后命中显式校名映射时替换，否则原样保留（含空白/NFKC 原值）。"""
    if value is None or (isinstance(value, float) and value != value):
        return value
    key = normalizer.norm_text(value)
    if key is None:
        return value
    target = config.SCHOOL_NAME_MAP.get(str(key))
    return target if target is not None else value


def _project_a_display(outcome):
    cols = _a_original_columns(outcome)
    display = getattr(outcome, "A_display", None)
    if display is None:
        # 兼容无原始展示视图的直调路径：按去空白后的逻辑名取原值，列名仍用原始名。
        src = outcome.A_scope_raw.reset_index(drop=True)
        out = pd.DataFrame(index=src.index)
        for orig in cols:
            logical = str(orig).strip()
            out[orig] = src[logical].to_numpy() if logical in src.columns else None
    else:
        out = _display_a_scope(outcome).reindex(columns=cols).copy()
    out = out.where(out != "", None)
    school_col = _original_name(cols, config.A_COLUMNS["school_id"])
    if school_col is not None:
        out[school_col] = out[school_col].map(_display_school)
    return out


def build_sheet_a(outcome):
    """ASHEET：A 原始展示列 + 7 个原因列（含 B_ID）。"""
    out = _project_a_display(outcome)
    judgment = _judgment(outcome)
    for col in ("match_status", "match_rule", "match_level_cn", "reason", "reason_desc", "risk"):
        out[col] = judgment[col].to_numpy()
    final = outcome.final.reset_index(drop=True)
    out["B_ID"] = final["bi"].where(final["status"] == "MATCH", None).to_numpy()
    return out


def _a_number_by_b(outcome):
    """B_ID -> 对应 A 的编号（按配置列，不硬编码“编号”）。"""
    a_numbers = outcome.A_scope_raw[config.A_NUMBER_COLUMN].reset_index(drop=True)
    final = outcome.final
    out = {}
    for row in final.itertuples(index=False):
        if row.status != "MATCH" or row.bi is None:
            continue
        out[str(row.bi)] = a_numbers.iloc[int(row.a_pos)]
    return out


def _a_plan_by_b(outcome):
    """B_ID -> 对应 A 的“计划人数”（原招生计划表）。"""
    col = config.A_COLUMNS.get("plan_count", "计划人数")
    a_plan = outcome.A_scope_raw[col].reset_index(drop=True)
    out = {}
    for row in outcome.final.itertuples(index=False):
        if row.status != "MATCH" or row.bi is None:
            continue
        out[str(row.bi)] = a_plan.iloc[int(row.a_pos)]
    return out


def build_sheet_b(outcome):
    """BSHEET：B 全量输入原始展示列 + 匹配状态 / 关联e_id / B_ID（同名维护列原位更新）。"""
    cols = list(getattr(outcome, "b_original_columns", None) or outcome.B_all_raw.columns)
    display = getattr(outcome, "B_display", None)
    if display is None:
        src = outcome.B_all_raw.reset_index(drop=True)
        out = pd.DataFrame(index=src.index)
        for orig in cols:
            logical = str(orig).strip()
            out[orig] = src[logical].to_numpy() if logical in src.columns else None
    else:
        out = _display_b_all(outcome).reindex(columns=cols).copy()
    out = out.where(out != "", None)

    b_log = outcome.B_all_raw.reset_index(drop=True)
    b_id = b_log["b_id"].reset_index(drop=True)
    matched_ids = frozenset(outcome.final.loc[outcome.final["status"] == "MATCH", "bi"].dropna())
    filter_reason = outcome.b_filter_reasons.reset_index(drop=True)

    is_filtered = filter_reason != ""
    is_missing_required = b_id.isin(outcome.b_missing_required_ids)
    is_matched = b_id.isin(matched_ids)

    status = pd.Series(B_STATUS_UNMATCHED, index=out.index, dtype=object)
    status = status.where(~is_matched, B_STATUS_MATCHED)
    status = status.where(~(is_missing_required & ~is_filtered), B_STATUS_MISSING_REQUIRED)
    status = status.where(~is_filtered, "未参与匹配(" + filter_reason + ")")

    b_to_a = _a_number_by_b(outcome)
    values = {
        "匹配状态": status,
        "关联e_id": b_id.map(b_to_a),
        "B_ID": b_id,
    }
    for logical, series in values.items():
        orig = _original_name(cols, logical)
        if orig is not None:
            out[orig] = series.to_numpy()
        else:
            out[logical] = series.to_numpy()
    school_col = _original_name(cols, config.B_COLUMNS["school_id"])
    if school_col is not None:
        out[school_col] = out[school_col].map(_display_school)
    return out


def _output_number(value):
    """t25 输出赋值有效值：数字/纯数字文本，0 有效；空/非法/非有限返回 None（不改 norm_number）。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, numbers.Real):
        f = float(value)
        return f if math.isfinite(f) else None
    s = normalizer.norm_text(value)
    if s is None or not normalizer._NUMBER_RE.fullmatch(s):
        return None
    f = float(s)
    return f if math.isfinite(f) else None


def build_sheet_match(outcome):
    """匹配表：A 原列（缺失目标列追加）+ B 四元数据 + A 四判定 + 12 目标赋值。"""
    out = _project_a_display(outcome)
    final = outcome.final.reset_index(drop=True)
    display_b = _display_b_all(outcome)
    b_log = outcome.B_all_raw.reset_index(drop=True)
    b_ids = b_log["b_id"].tolist()

    # 目标列名先按 strip 对应原表头；有原名则保留原名/位置，无才追加规范名
    target_cols = {}
    for target, _src in config.MATCH_SCORE_TARGETS:
        orig = _original_name(out.columns, target)
        if orig is None:
            out[target] = None
            target_cols[target] = target
        else:
            target_cols[target] = orig

    for meta in config.B_OUTPUT_META_COLUMNS:
        orig = _original_name(display_b.columns, meta)
        if orig is None:
            print(f"[警告] B 输入缺少输出元数据列：{meta}，匹配表该列按空输出")
            out[meta] = None
        else:
            mapping = dict(zip(b_ids, display_b[orig].tolist()))
            out[meta] = final["bi"].map(mapping)
    judgment = _judgment(outcome)
    for col in config.MATCH_JUDGMENT_COLUMNS:
        out[col] = judgment[col].to_numpy()

    # t25：MATCH 逐 B 源字段判断；B 有效(含0)→基础与最近一年同时回填；
    # B 空/缺源/非法→对应目标保留 A 原值；非 MATCH 12 目标保留 A 原值。
    status = final["status"].astype(str).to_numpy()
    bis = final["bi"].to_numpy()
    for target, src in config.MATCH_SCORE_TARGETS:
        col = target_cols[target]
        src_col = _original_name(display_b.columns, src)
        b_by_id = dict(zip(b_ids, display_b[src_col].tolist())) if src_col is not None else {}
        original = out[col].tolist()
        values = []
        for i in range(len(final)):
            if status[i] != "MATCH":
                values.append(original[i])  # 用户最终口径：非 MATCH 保留 A 原值/类型
                continue
            bv = _output_number(b_by_id.get(bis[i]))
            values.append(bv if bv is not None else original[i])
        out[col] = values
    # t31：匹配表只输出 MATCH 行；按 final 位置布尔数组过滤（不假设索引标签）
    if len(out) != len(final):
        raise FatalDataError(f"匹配表构建行数({len(out)})与final({len(final)})不一致")
    keep = np.flatnonzero(status == "MATCH")
    out = out.iloc[keep].reset_index(drop=True)
    return out


def _tmp_path(path):
    return path.with_name(f".{path.stem}.{os.getpid()}.tmp{path.suffix}")


def write_output(sheets, path):
    """写出 {sheet 名: DataFrame} 到单个 Excel（多 sheet）。

    临时文件 + os.replace；失败抛 OutputWriteError，不留临时文件。
    任一 sheet 为空时只写表头并警告；任一 sheet 超过 Excel 单表行数上限时打印警告
    （仍写入该 sheet，Excel 会在打开时截断/报错，这里不静默丢数据，不做自动改写 CSV
    —— 多 sheet 场景下 CSV 无法承载，由用户决定如何处理超限数据）。
    """
    path = Path(path)
    if os.environ.get("ABC_PROTECT_FORMAL") == "1" and config.is_formal_result_path(path):
        raise OutputWriteError(f"测试环境禁止写入正式结果文件：{path}")
    for name, df in sheets.items():
        if len(df) == 0:
            print(f"[警告] sheet「{name}」行数为 0，仅写出表头")
        if len(df) > config.EXCEL_MAX_DATA_ROWS:
            print(f"[警告] sheet「{name}」行数 {len(df)} 超过 Excel 单表上限 "
                  f"{config.EXCEL_MAX_DATA_ROWS}，数据可能无法完整写入")

    tmp = _tmp_path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with pd.ExcelWriter(tmp, engine="openpyxl") as writer:
            for name, df in sheets.items():
                df.to_excel(writer, sheet_name=name, index=False)
        os.replace(tmp, path)
    except Exception as e:  # noqa: BLE001 - 统一包装
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise OutputWriteError(f"输出文件写入失败：{path}，原因：{type(e).__name__}: {e}") from e
    return path


def _print_counts(title, labels, series):
    counts = series.value_counts() if series is not None else {}
    print(f"{title}:")
    for label in labels:
        print(f"  {label}: {int(counts.get(label, 0))}")


def _u04_field_distribution(final):
    detail = final.loc[final["reason"] == "U04", "reason_detail"]
    if detail.empty:
        return pd.Series(dtype="int64")
    parts = (detail.str.removeprefix("CONFLICTS=").str.split("|").explode()
             .str.split(":").str[-1].str.split(",").explode())
    return parts[parts != ""].value_counts()


def print_stats(outcome, path, t0):
    """输出成功后的统计（Config 中每个取值都打印，0 也打印）。"""
    final = outcome.final
    sheet_a = outcome.sheet_a
    sheet_b = outcome.sheet_b
    sheet_match = outcome.sheet_match
    print("\n========== 完成 ==========")
    print(f"输出文件: {path}")
    print(f"A 表原始行数: {outcome.A_raw_rows}")
    print(f"ASHEET 行数: {len(sheet_a)}")
    print(f"被输出范围排除的 A 行数: {outcome.A_raw_rows - len(sheet_a)}")
    print(f"BSHEET 行数（B 表全量）: {len(sheet_b)}")
    print(f"匹配表行数（status=MATCH）: {len(sheet_match)}")
    n_review = int((final["status"].astype(str) == "REVIEW").sum())
    n_unmatch = int((final["status"].astype(str) == "UNMATCH").sum())
    print(f"[输出] 匹配表仅写 MATCH 行：{len(sheet_match)} 条（A 范围 {len(sheet_a)} 条；"
          f"REVIEW {n_review}、UNMATCH {n_unmatch} 不写入匹配表）")
    _print_counts("match_status 数量", STATUSES, final["status"])
    _print_counts("match_level 数量", LEVELS, final["level"])
    cn_labels = [config.LEVEL_CN[k] for k in LEVELS] + [config.NOT_MATCH_CN]
    _print_counts("match_level_cn 数量", cn_labels, sheet_a["match_level_cn"])
    _print_counts("规则命中数量", [r[0] for r in config.RULE_TABLE], final["rule"])
    _print_counts("reason 数量", list(config.REASON_CODES), final["reason"])
    risk_counts = final["risk"].explode().value_counts()
    print("风险标签出现次数:")
    for tag in config.RISK_TAGS:
        print(f"  {tag}: {int(risk_counts.get(tag, 0))}")
    weak_review = int(((sheet_a["match_status"] == "REVIEW") &
                       sheet_a["reason_desc"].fillna("").str.contains("弱冲突")).sum())
    print(f"弱冲突导致的 REVIEW: {weak_review}")

    dist = _u04_field_distribution(final)
    print("U04 冲突字段分布（候选级）:")
    if dist.empty:
        print("  （无）")
    for name, cnt in dist.items():
        print(f"  {name}: {int(cnt)}")

    for table in ("A", "B"):
        rep = outcome.normalize_reports.get(table)
        if rep is None:
            continue
        parts = " ".join(f"{k}={rep.batch_check_counts.get(k, 0)}" for k in normalizer.BATCH_CHECK_VALUES)
        print(f"{table} 批次核查: {parts}")
    print(f"总耗时: {time.time() - t0:.1f}s")


def print_unmatched_remarks(outcome, top=UNMATCHED_REMARK_TOP):
    """A/B 侧未命中任何备注标签的原文：次数降序、原文升序，前 top 条。"""
    for table in ("A", "B"):
        rep = outcome.normalize_reports.get(table)
        if rep is None:
            continue
        counts = Counter()
        for (text, hit), n in rep.remark_hits.items():
            if not hit:
                counts[text] += n
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        print(f"\n{table} 侧未命中备注标签的原文（前{top}条）:")
        for text, cnt in ordered[:top]:
            print(f"  {cnt}\t{text}")
        print(f"未命中原文的不同取值总数: {len(ordered)}")


def print_unmatched_major_keywords(outcome, top=UNMATCHED_REMARK_TOP):
    """A/B 专业名称括号片段中未命中备注关键词的原文，按侧分别输出。"""
    for table in ("A", "B"):
        rep = outcome.normalize_reports.get(table)
        if rep is None:
            continue
        counts = Counter()
        for (text, hit), n in rep.major_name_hits.items():
            if not hit:
                counts[text] += n
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        print(f"\n{table} 侧专业名称括号片段未命中备注关键词（前{top}条）:")
        for text, cnt in ordered[:top]:
            print(f"  {cnt}\t{text}")
        print(f"未命中片段的不同取值总数: {len(ordered)}")


def keyword_candidates_frame(outcome):
    """把所有 A/B 备注/专业名称片段整理成可编辑的关键词候选表。"""
    rows = []
    for table in ("A", "B"):
        rep = outcome.normalize_reports.get(table)
        if rep is None:
            continue
        for source, hits in (("备注", rep.remark_hits),
                             ("专业名称括号", rep.major_name_hits)):
            for (text, hit), n in hits.items():
                rows.append({
                    "表": table,
                    "来源": source,
                    "原文": text,
                    "次数": int(n),
                    "已命中关键词": bool(hit),
                })
    frame = pd.DataFrame(rows, columns=["表", "来源", "原文", "次数", "已命中关键词"])
    if len(frame):
        frame = frame.sort_values(
            ["已命中关键词", "次数", "原文"], ascending=[True, False, True],
            kind="stable").reset_index(drop=True)
    return frame


def write_keyword_report(outcome, path=None):
    """写出关键词候选 CSV；失败只警告，不影响主匹配结果。"""
    path = Path(config.KEYWORD_REPORT if path is None else path)
    frame = keyword_candidates_frame(outcome)
    tmp = _tmp_path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(tmp, index=False, encoding="utf-8-sig")
        os.replace(tmp, path)
        print(f"\n关键词候选报告: {path}（{len(frame)} 行，按“未命中、次数降序”排序）")
        return path
    except Exception as e:  # noqa: BLE001 - 诊断文件失败不影响主结果
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        print(f"[警告] 关键词候选报告写入失败：{path}，原因：{type(e).__name__}: {e}")
        return None


# ============================================================
# 硬规则诊断 CSV（Requirement 5 第 7、8 条）
# ============================================================


def _hard_rule_value_rows(outcome):
    import hard_rules as hr

    counts = {}

    def add(rule, value, side, n):
        key = (rule, value)
        row = counts.setdefault(key, [0, 0])
        row[0 if side == "A" else 1] += int(n)

    def add_prof(series, side):
        vals = series.map(hr.prof_values)
        nonempty = vals.map(len) > 0
        flat = vals[nonempty].explode()
        for value, n in flat.value_counts().items():
            add("专业标签", value, side, n)
        empty = int((~nonempty).sum())
        if empty:
            add("专业标签", "（空）", side, empty)

    def add_batch(series, side):
        mapped = series.map(lambda v: normalizer.norm_text(v))
        mapped = mapped.map(lambda v: "（空）" if v is None else v)
        for value, n in mapped.value_counts().items():
            add("批次性质", value, side, n)

    a = outcome.A_scope_raw
    b = getattr(outcome, "B_kept_raw", None)
    if b is None:
        b = outcome.B_all_raw
    if config.A_PROF_COLUMN in a.columns:
        add_prof(a[config.A_PROF_COLUMN], "A")
    if config.A_BATCH_NATURE_COLUMN in a.columns:
        add_batch(a[config.A_BATCH_NATURE_COLUMN], "A")
    if config.B_PROF_COLUMN in b.columns:
        add_prof(b[config.B_PROF_COLUMN], "B")
    if config.B_BATCH_NATURE_COLUMN in b.columns:
        add_batch(b[config.B_BATCH_NATURE_COLUMN], "B")
    rows = []
    for (rule, value), (na, nb) in counts.items():
        rows.append({"规则": rule, "取值": value, "A侧行数": na, "B侧行数": nb,
                     "仅一侧出现": "是" if (na == 0) != (nb == 0) else "否"})
    rows.sort(key=lambda r: (r["规则"], r["取值"]))
    return rows


def _hard_rule_elim_rows(outcome):
    stats = {"专业标签": [0, set(), set()], "批次性质": [0, set(), set()]}
    records = getattr(outcome, "hard_rule_records", {})
    for rec in records.values():
        for a_pos, rejected in rec.get("rejected", {}).items():
            for bid, fields in rejected:
                for name in fields:
                    row = stats[name]
                    row[0] += 1
                    row[1].add(a_pos)
                    row[2].add(bid)
    return [{"规则": name, "淘汰候选对数": stats[name][0],
             "涉及A数": len(stats[name][1]), "涉及B数": len(stats[name][2])}
            for name in ("专业标签", "批次性质")]


def write_hard_rule_diagnostics(outcome, path):
    """在结果工作簿旁写出两个硬规则诊断 CSV（utf-8-sig，后缀与结果文件一致）。"""
    path = Path(path)
    suffix = path.stem[len("匹配结果"):] if path.stem.startswith("匹配结果") else ""
    out_dir = path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    value_csv = out_dir / f"硬规则取值对照{suffix}.csv"
    elim_csv = out_dir / f"硬规则淘汰统计{suffix}.csv"
    pd.DataFrame(_hard_rule_value_rows(outcome),
                 columns=["规则", "取值", "A侧行数", "B侧行数", "仅一侧出现"]).to_csv(
        value_csv, index=False, encoding="utf-8-sig", lineterminator="\n")
    pd.DataFrame(_hard_rule_elim_rows(outcome),
                 columns=["规则", "淘汰候选对数", "涉及A数", "涉及B数"]).to_csv(
        elim_csv, index=False, encoding="utf-8-sig", lineterminator="\n")
    return value_csv, elim_csv


# ============================================================
# 入口编排
# ============================================================


@dataclass(frozen=True)
class RunPaths:
    input_a: Path
    input_b: Path
    output: Path
    keyword_report: Path
    sheet_a: object = 0
    sheet_b: object = 0


def parse_args(argv=()):
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--input-a")
    parser.add_argument("--input-b")
    parser.add_argument("--sheet-a")
    parser.add_argument("--sheet-b")
    parser.add_argument("--output")
    parser.add_argument("--stage", type=int)
    parser.add_argument("--testtmp", action="store_true")
    parser.add_argument("--claim-mode", choices=("pre", "post", "off"))
    parser.add_argument("--claim-dry-run", action="store_true")
    parser.add_argument("--no-diagnostics", action="store_true")
    parser.add_argument("--similarity-backtest", action="store_true")
    return parser.parse_args(list(argv))


def _sheet_value(value):
    if value is None:
        return 0
    text = str(value)
    return int(text) if text.isdigit() else text


def resolve_run_paths(args):
    input_a = Path(args.input_a) if args.input_a else Path(config.INPUT_A)
    input_b = Path(args.input_b) if args.input_b else Path(config.INPUT_B)
    output = Path(args.output) if args.output else Path(
        config.default_output_path(input_a, input_b) if (args.input_a or args.input_b) else config.OUTPUT
    )
    if args.stage is not None:
        output = output.with_name(f"{output.stem}_S{args.stage}{output.suffix}")
    if args.testtmp:
        output = Path(config.TESTTMP_DIR) / output.name
    suffix = output.stem[len("匹配结果"):] if output.stem.startswith("匹配结果") else ""
    keyword = output.parent / f"备注关键词候选{suffix}.csv"
    if not args.output and not args.stage and not args.testtmp and not (args.input_a or args.input_b):
        keyword = Path(config.KEYWORD_REPORT)
    return RunPaths(
        input_a=input_a, input_b=input_b, output=output, keyword_report=keyword,
        sheet_a=_sheet_value(args.sheet_a), sheet_b=_sheet_value(args.sheet_b),
    )


def main(argv=()):
    t0 = time.time()
    args = parse_args(argv)
    paths = resolve_run_paths(args)
    # t24：输出不得等于任一输入，避免覆盖用户 A/B
    out_abs = Path(paths.output).resolve()
    for label, p in (("A", paths.input_a), ("B", paths.input_b)):
        if out_abs == Path(p).resolve():
            raise FatalDataError(f"输出路径不得与输入 {label} 相同：{paths.output}")
    print(f"[路径] A 输入: {Path(paths.input_a).resolve()}")
    print(f"[路径] B 输入: {Path(paths.input_b).resolve()}")
    print(f"[路径] 输出:   {Path(paths.output).resolve()}")
    print(f"[路径] 关键词报告: {Path(paths.keyword_report).resolve()}")
    config.validate_config()
    plan_dict = None  # 计划标签已删除，不再读取 Detail-sort.xlsx

    # Req10：先读两表原始表头，集中校验契约；之后才允许过滤/预筛/标准化/写出。
    # O02：原始展示视图（原始头/原值/原类型）与逻辑视图（strip 头）分离。
    B_display = loader.read_table(paths.input_b, paths.sheet_b, strip_headers=False)
    A_display = loader.read_table(paths.input_a, paths.sheet_a, strip_headers=False)
    b_original_columns = list(B_display.columns)
    a_original_columns = list(A_display.columns)
    A_raw = A_display.copy()
    B_raw = B_display.copy()
    A_raw.columns = loader._normalized_headers(A_raw.columns)
    B_raw.columns = loader._normalized_headers(B_raw.columns)
    loader.validate_input_contract(A_raw.columns, B_raw.columns)

    a_batch = loader.read_a_batch_table(config.A_BATCH_TABLE)
    prov_list = loader.read_province_batch_list(config.PROVINCE_BATCH_LIST, config.PROVINCE_BATCH_SHEET)

    B_raw = loader.assign_b_ids(B_raw)
    loader.check_columns(B_raw, config.B_COLUMNS, "B")
    B_all_raw = B_raw  # 全量（check_columns 之后、filter_b 之前），BSHEET 使用
    b_filter_reasons = loader.filter_reasons(B_raw)
    B_kept, b_filter_report = loader.filter_b(B_raw)

    loader.check_columns(A_raw, config.A_COLUMNS, "A")
    A_raw = loader.add_a_derived_columns(A_raw)

    outcome = run_matching(A_raw, B_kept, a_batch, prov_list, config, plan_dict=plan_dict,
                           output_dir=Path(paths.output).parent)
    outcome.final = _mark_match_hits(outcome.final, outcome.A_std, outcome.B_std)
    outcome.b_filter_report = b_filter_report
    outcome.B_all_raw = B_all_raw
    outcome.b_filter_reasons = b_filter_reasons
    outcome.a_original_columns = a_original_columns
    outcome.b_original_columns = b_original_columns
    outcome.A_display = A_display
    outcome.B_display = B_display

    outcome.sheet_a = build_sheet_a(outcome)
    outcome.sheet_b = build_sheet_b(outcome)
    outcome.sheet_match = build_sheet_match(outcome)

    path = write_output({
        SHEET_NAME_A: outcome.sheet_a,
        SHEET_NAME_B: outcome.sheet_b,
        SHEET_NAME_MATCH: outcome.sheet_match,
    }, paths.output)
    write_hard_rule_diagnostics(outcome, path)
    print_stats(outcome, path, t0)
    print_unmatched_remarks(outcome)
    print_unmatched_major_keywords(outcome)
    write_keyword_report(outcome, paths.keyword_report)
    return 0


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except MatchingError as err:
        print(f"[错误] {type(err).__name__}: {err}")
        sys.exit(err.exit_code)
