# -*- coding: utf-8 -*-
"""t17 F01–F07 回归：生产排序路径、弱冲突、无损位宽、R501、关键词组、claim、来源。"""
from pathlib import Path

import numpy as np
import pandas as pd

import config
import conflict_check
import global_check
import loader
import main
import normalizer
import resolver
from factories import make_b_table


def _frame(rows):
    data = {k: [r.get(k) for r in rows] for k in resolver._RESOLVE_ONE_DEFAULTS}
    for k in ("remark_mask", "major_name_mask"):
        data[k] = [int(r.get(k) or 0) for r in rows]
    data["remark_major_core"] = [r.get("remark_major_core", "") for r in rows]
    return pd.DataFrame(data, dtype=object)


def _edges(n):
    return pd.DataFrame({"a_pos": [0] * n, "b_pos": list(range(n)),
                         "b_id": [f"B_{i}" for i in range(n)],
                         "recall_mask": [1] * n})


def _resolved(A, B):
    _, cols = resolver._sorted_edge_arrays(A, B, _edges(len(B)))
    return resolver.decide_for_a(0, 2, cols)


def _base(**kw):
    d = {"school_id": "1", "province": "河北", "major_name": "法学"}
    d.update(kw)
    return d


def _free_tags(n):
    ex = normalizer.get_tag_extras()
    grouped = {t for _g, _m, members in ex.groups for t in members}
    names = [t for t in ex.tag_names if t not in grouped]
    bits = [1 << list(ex.tag_names).index(t) for t in names[:n]]
    mask = 0
    for b in bits:
        mask |= b
    return mask


def test_f01_exact_remark_does_not_override_layer():
    A = _frame([{"layer": "本科", "remark_major_core": "相同备注"}])
    B = _frame([{"layer": "本科", "remark_major_core": "另一备注"},
                {"layer": "专科", "remark_major_core": "相同备注"}])
    r = _resolved(A, B)
    assert r.bi == "B_0"


def test_f02_weak_rank_and_review_detail():
    A = _frame([{"gender": "原则上男"}, {"gender": None}])
    B = _frame([{"gender": "女"}, {"gender": "女"}])
    st = resolver.compare_edges(A, B, [0, 1], [0, 1])
    enc = resolver.encode_keys(st)
    assert enc["rank_code"][1] > enc["rank_code"][0]
    r = resolver.resolve_one(_base(gender="原则上男"), [{"b_id": "B_1", "gender": "女"}])
    assert (r.status, r.reason) == ("REVIEW", "U02")
    out, _ = global_check.allocate([r])
    assert "弱冲突" in (out[0].reason_detail or "")


def test_f02_global_fallback_never_matches_weak_entry():
    # A1 争 B1 输给 A2 后回退到带性别弱冲突的 B2，必须 REVIEW 而非 MATCH。
    a1 = _base(layer="专科", gender="原则上男")
    r1 = resolver.resolve_one(a1, [
        {"b_id": "B_1", "layer": "本科", "gender": "男"},
        {"b_id": "B_2", "layer": "本科", "gender": "女"},
    ])
    a2 = _base(layer="本科")
    r2 = resolver.resolve_one(a2, [{"b_id": "B_1", "layer": "本科", "gender": "男"}])
    out, _ = global_check.allocate([r1, r2])
    assert out[0].status == "REVIEW"
    assert "弱冲突" in (out[0].reason_detail or "")
    assert out[1].status == "MATCH" and out[1].bi == "B_1"


def test_f03_keyword_bits_are_lossless():
    states = {k: np.array([0, 0], dtype=np.int8) for k in resolver.EDGE_STATE_NAMES}
    states.update(major_tag_penalty=np.array([0, 0]), keyword_common=np.array([15, 16]))
    ranks = resolver.encode_keys(states)["rank_code"]
    assert ranks[1] > ranks[0]
    states.update(major_tag_penalty=np.array([64, 128]), keyword_common=np.array([0, 0]))
    ranks = resolver.encode_keys(states)["rank_code"]
    assert ranks[0] > ranks[1]


def test_f03_cross_a_allocation_uses_same_key():
    ex = normalizer.get_tag_extras()
    names = list(ex.tag_names)
    grouped = {t for _g, _m, members in ex.groups for t in members}
    free = [t for t in names if t not in grouped][:17]
    m16 = 0
    for t in free[:16]:
        m16 |= 1 << names.index(t)
    m17 = m16 | (1 << names.index(free[16]))
    b = {"b_id": "B_1", "remark_mask": m17}
    r1 = resolver.resolve_one(_base(remark_mask=m16), [dict(b)])
    r2 = resolver.resolve_one(_base(remark_mask=m17), [dict(b)])
    from global_check import allocate
    out, _ = allocate([r1, r2])
    assert out[1].status == "MATCH" and out[1].bi == "B_1"
    assert out[0].reason == "U03"


def test_f04_r501_prefers_prof_over_keyword():
    a = _base(prof_set=frozenset({"师范"}), remark_mask=1)
    r = resolver.resolve_one(a, [
        {"b_id": "prof_better", "prof_set": frozenset({"师范"}), "remark_mask": 0},
        {"b_id": "keyword_better", "prof_set": frozenset(), "remark_mask": 1},
    ])
    assert (r.bi, r.rule) == ("prof_better", "R501")


def test_f05_group_one_to_many_hard_and_guard_consistent():
    ex = normalizer.get_tag_extras()
    gname, _gm, members = next(g for g in ex.groups if len(g[2]) >= 3)
    names = list(ex.tag_names)
    a_tag = 1 << names.index(members[0])
    b_tags = (1 << names.index(members[1])) | (1 << names.index(members[2]))
    A = _frame([{"remark_mask": a_tag}])
    B = _frame([{"remark_mask": b_tags}])
    st = resolver.compare_edges(A, B, [0], [0])
    assert bool(st["hard_conflict"][0]) is True
    assert not conflict_check.check_pair(A, B, 0, 0).ok


def test_f06_claim_ignores_nonhard_code():
    A = _frame([{"major_code": "01", "prof_set": frozenset()}])
    B = _frame([{"major_code": "02", "prof_set": frozenset()}])
    assert conflict_check.check_pair(A, B, 0, 0, scope="claim").ok


def test_f06_release_cannot_skip_hard_conflicts():
    A = _frame([{"major_group": "01"}])
    B = _frame([{"major_group": "02"}])
    for cls in ("专业组代码", "关键词组", "专业代码"):
        assert not conflict_check.check_pair(
            A, B, 0, 0, release=frozenset({cls})).ok


def test_f07_mark_r705_preserves_existing_detail():
    final = pd.DataFrame({
        "status": ["MATCH"], "bi": ["B_1"], "a_pos": [0],
        "rule": ["R101"], "level": ["NORMAL"], "reason": [None],
        "reason_detail": ["已有原因"], "risk": [()],
    })
    A_std = pd.DataFrame({"prof_set": [frozenset({"师范"})], "a_pos": [0]})
    B_std = pd.DataFrame({"b_id": ["B_1"], "prof_set": [frozenset()]})
    out = main._mark_r705(final, A_std, B_std)
    assert "已有原因" in out.at[0, "reason_detail"]
    assert config.RISK_PROF_EMPTY in out.at[0, "reason_detail"]


def test_f07_gender_fallback_only_from_keyword():
    b = make_b_table([{"关键字": "仅招女"}])
    b[config.B_GENDER_COLUMN] = ""
    b = loader.assign_b_ids(b)
    b_std, _ = normalizer.normalize_b(b, {}, verbose=False)
    assert b_std["gender"].iloc[0] == "女"
