# -*- coding: utf-8 -*-
"""后置补救通道（review_second / review_fallback / last_pair / _final_unique_pair）与防呆回归测试。"""
import pandas as pd

import config
import last_pair
import loader
import main
import normalizer
import resolver
import review_fallback
import review_second
import similarity_fallback as sf
from factories import make_b_table


def _std_frame(rows):
    base = {k: None for k in resolver._RESOLVE_ONE_DEFAULTS}
    base.update({
        "school_id": "测试大学", "province": "重庆", "major_base": "土木工程",
        "collect": False, "layer": "本科", "subject": "物理类",
        "batch_name": "本科批", "batch_name_std": "本科批",
        "batch_nature": "普通类", "prof_set": frozenset(), "gender": None,
        "remark_mask": 0, "major_name_mask": 0, "keyword_mask": 0,
        "remark_struct": None, "remark_major_core": "", "similarity_text": "",
    })
    out = []
    for idx, r in enumerate(rows):
        item = dict(base)
        item.update(r)
        out.append(item)
    return pd.DataFrame(out, dtype=object)


def _final_frame(rows):
    base = {
        "a_pos": 0, "a_row": 2, "status": "REVIEW", "bi": None, "rule": None,
        "level": None, "reason": "U02", "risk": (), "reason_detail": "",
        "assignable": False, "fallback": False,
    }
    out = []
    for r in rows:
        item = dict(base)
        item.update(r)
        out.append(item)
    return pd.DataFrame(out, dtype=object)


# ============================================================
# 1. review_second（R701）
# ============================================================


def test_review_second_pre_guard_prevents_illegal_rival_blocking_valid_match():
    """前置硬规则：非法的国家专项 A 不得把地方专项 B 的争用数顶成 2 而挤死合法的地方专项 A。"""
    A_std = _std_frame([
        {"a_pos": 0, "a_row": 2, "prof_set": frozenset({"国家专项"}),
         "similarity_text": "(隧道与地下工程卓越班)(国家专项)"},
        {"a_pos": 1, "a_row": 3, "prof_set": frozenset({"地方专项"}),
         "similarity_text": "(隧道与地下工程卓越班)(地方专项)"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_00000001", "prof_set": frozenset({"地方专项"}),
         "similarity_text": "隧道与地下工程卓越班"},
    ])
    final = _final_frame([
        {"a_pos": 0, "a_row": 2, "reason": "U02"},
        {"a_pos": 1, "a_row": 3, "reason": "U02"},
    ])
    out, added = review_second.apply_second_pass(A_std, B_std, final)
    assert added == 1
    assert out.at[0, "status"] == "REVIEW"
    assert out.at[1, "status"] == "MATCH" and out.at[1, "bi"] == "B_00000001"
    assert out.at[1, "rule"] == "R701"


def test_review_second_pre_guard_unlocks_secondary_legal_b_and_counts_accurately():
    """前置硬规则：非法 B 被过滤后，唯一合法 B 被选中；且返回条数严格等于实际写入条数。"""
    A_std = _std_frame([
        {"a_pos": 0, "a_row": 2, "prof_set": frozenset(), "similarity_text": "(5000元)"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_00000001", "prof_set": frozenset({"地方专项"}), "similarity_text": ""},
        {"b_pos": 1, "b_id": "B_00000002", "prof_set": frozenset(), "similarity_text": ""},
    ])
    final = _final_frame([{"a_pos": 0, "a_row": 2}])
    out, added = review_second.apply_second_pass(A_std, B_std, final)
    assert added == 1
    assert out.at[0, "status"] == "MATCH" and out.at[0, "bi"] == "B_00000002"

    # 自定义 guard 全拦截时，返回条数必须为 0（不可虚报）
    out2, added2 = review_second.apply_second_pass(
        A_std, B_std, final, guard=lambda *_args: False
    )
    assert added2 == 0
    assert out2.at[0, "status"] == "REVIEW"


# ============================================================
# 2. review_fallback（R501）与 last_pair（R702）
# ============================================================


def test_review_fallback_disambiguates_u03_competitors_by_major_group():
    """review_fallback：同组 U03 竞争者在空闲 B 上按专业组唯一选中目标 A。"""
    A_std = _std_frame([
        {"a_pos": 0, "a_row": 2, "major_group": "101"},
        {"a_pos": 1, "a_row": 3, "major_group": "102"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_00000001", "major_group": "102"},
    ])
    final = _final_frame([
        {"a_pos": 0, "a_row": 2, "reason": "U03", "reason_detail": "B_MULTI_USED;B_ID=B_00000099;A_ROWS=2,3"},
        {"a_pos": 1, "a_row": 3, "reason": "U03", "reason_detail": "B_MULTI_USED;B_ID=B_00000099;A_ROWS=2,3"},
    ])
    out, changed = review_fallback.apply_review_fallback(final, A_std, B_std)
    assert changed == 1
    assert out.at[0, "status"] == "REVIEW"
    assert out.at[1, "status"] == "MATCH" and out.at[1, "bi"] == "B_00000001"
    assert out.at[1, "rule"] == "R501"


def test_review_fallback_blocks_multi_a_blind_pick_when_a_rows_empty():
    """榆林大学场景：A_ROWS= 为空时不得退化成仅当前 A，必须看到同组全部未匹配 A（含 U02/U03）。"""
    A_std = _std_frame([
        {"a_pos": 0, "a_row": 2, "similarity_text": "(定向至榆林市榆阳区就业)"},
        {"a_pos": 1, "a_row": 3, "similarity_text": "(国际创意学院项目)"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_00000001", "similarity_text": "ICC"},
    ])
    final = _final_frame([
        {"a_pos": 0, "a_row": 2, "reason": "U03", "reason_detail": "B_MULTI_USED;REJECTED=B_00000001[A_ROWS=]"},
        {"a_pos": 1, "a_row": 3, "reason": "U02", "reason_detail": "TIED=B_00000001"},
    ])
    out, changed = review_fallback.apply_review_fallback(final, A_std, B_std)
    assert changed == 0
    assert list(out["status"]) == ["REVIEW", "REVIEW"]


def test_review_fallback_blocks_multi_free_b_blind_pick_by_row_order():
    """外交学院场景：1 条未匹配 A 面对多条同等空闲 B（如不同省份定向），不得按行序盲抓第 1 条。"""
    A_std = _std_frame([
        {"a_pos": 0, "a_row": 2, "similarity_text": "(只招英语语种考生)"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_00000001", "similarity_text": "江苏"},
        {"b_pos": 1, "b_id": "B_00000002", "similarity_text": "四川"},
        {"b_pos": 2, "b_id": "B_00000003", "similarity_text": "浙江"},
    ])
    final = _final_frame([
        {"a_pos": 0, "a_row": 2, "reason": "U03", "reason_detail": "B_MULTI_USED;REJECTED=B_00000001[A_ROWS=]"},
    ])
    out, changed = review_fallback.apply_review_fallback(final, A_std, B_std)
    assert changed == 0
    assert out.at[0, "status"] == "REVIEW"


def test_review_fallback_preserves_strict_1_to_1_rescue():
    """严格 1 对 1（同组仅 1 条未匹配 A 且仅 1 条合法空闲 B）仍可正常补救。"""
    A_std = _std_frame([
        {"a_pos": 0, "a_row": 2, "similarity_text": "(国际创意学院项目)"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_00000001", "similarity_text": "ICC"},
    ])
    final = _final_frame([
        {"a_pos": 0, "a_row": 2, "reason": "U03", "reason_detail": "B_MULTI_USED;REJECTED=B_00000001[A_ROWS=]"},
    ])
    out, changed = review_fallback.apply_review_fallback(final, A_std, B_std)
    assert changed == 1
    assert out.at[0, "status"] == "MATCH" and out.at[0, "bi"] == "B_00000001"


def test_last_pair_matches_strict_1_to_1_and_blocks_known_conflict():
    """last_pair：严格 1:1 且无冲突时匹配 R702；专业组冲突时拒绝覆盖。"""
    A_std = _std_frame([{"a_pos": 0, "a_row": 2, "major_group": "01"}])
    B_ok = _std_frame([{"b_pos": 0, "b_id": "B_00000001", "major_group": "01"}])
    B_bad = _std_frame([{"b_pos": 0, "b_id": "B_00000002", "major_group": "02"}])
    final = _final_frame([{"a_pos": 0, "a_row": 2}])

    out_ok, n_ok = last_pair.apply_last_pair(A_std, B_ok, final)
    assert n_ok == 1 and out_ok.at[0, "bi"] == "B_00000001" and out_ok.at[0, "rule"] == "R702"

    out_bad, n_bad = last_pair.apply_last_pair(A_std, B_bad, final)
    assert n_bad == 0 and out_bad.at[0, "status"] == "REVIEW"


# ============================================================
# 3. #7 / #8 / #9 防呆回归
# ============================================================


def test_normalize_b_respects_b_keyword_sources_without_gender_overwrite(monkeypatch):
    """#7：B 表性别兜底使用局部变量，不得覆盖 config.B_KEYWORD_SOURCES 计算出的 keyword_mask。"""
    monkeypatch.setattr(config, "B_KEYWORD_SOURCES", ("remark_major", "batch_remark_merged"))
    B = make_b_table([{
        "major_name": "法学",
        "batch": "本科提前批(公费师范)",
        "remark_major": "",
        "remark_batch": "中外合作",
    }])
    B = loader.assign_b_ids(B)
    B_std, _ = normalizer.normalize_b(B, {}, verbose=False)
    assert int(B_std.at[0, "keyword_mask"]) != 0


def test_final_unique_pair_ignores_missing_required_keys_copies_and_respects_guard():
    """#8 + #9：_final_unique_pair 不得把缺专业名(U05)的 A/B 误配在一起，且不原地修改入参、尊重 guard。"""
    A_std = _std_frame([
        {"a_pos": 0, "a_row": 2, "major_base": None},
        {"a_pos": 1, "a_row": 3, "major_base": "法学"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_00000001", "major_base": None},
        {"b_pos": 1, "b_id": "B_00000002", "major_base": "法学"},
    ])
    final = _final_frame([
        {"a_pos": 0, "a_row": 2, "status": "UNMATCH", "reason": "U05"},
        {"a_pos": 1, "a_row": 3, "status": "REVIEW", "reason": "U02"},
    ])
    orig_status = final["status"].tolist()

    out, added = main._final_unique_pair(final, A_std, B_std)
    assert added == 1
    assert out.at[0, "status"] == "UNMATCH" and out.at[0, "bi"] is None
    assert out.at[1, "status"] == "MATCH" and out.at[1, "bi"] == "B_00000002"
    # 入参 final 不得被原地修改
    assert final["status"].tolist() == orig_status

    # guard 拦截生效
    out_g, added_g = main._final_unique_pair(final, A_std, B_std, guard=lambda *_args: False)
    assert added_g == 0 and out_g.at[1, "status"] == "REVIEW"


def test_similarity_fallback_ignores_missing_required_keys():
    """#8：similarity_fallback（含相似度与备注存在性兜底）不得将缺失必需字段的 A/B 配对。"""
    A_std = _std_frame([
        {"a_pos": 0, "a_row": 2, "major_base": None, "similarity_text": "双培计划"},
        {"a_pos": 1, "a_row": 3, "major_base": None, "similarity_text": ""},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_00000001", "major_base": None, "similarity_text": "双培计划"},
        {"b_pos": 1, "b_id": "B_00000002", "major_base": None, "similarity_text": ""},
    ])
    final = _final_frame([
        {"a_pos": 0, "a_row": 2, "status": "UNMATCH", "reason": "U05"},
        {"a_pos": 1, "a_row": 3, "status": "UNMATCH", "reason": "U05"},
    ])
    out, added = sf.run_fallback(A_std, B_std, final)
    assert added == 0
    assert list(out["status"]) == ["UNMATCH", "UNMATCH"]


def test_layer_conflict_hard_eliminates_across_main_and_all_remedy_channels():
    """2026-12-11：本科/专科层次不一致直接淘汰，主流程与全部后置补救通道均不可配对。"""
    import conflict_check

    r = resolver.resolve_one(
        {"school_id": "测试大学", "province": "河北", "major_name": "电子商务", "layer": "本科", "subject": "物理类"},
        [{"b_id": "B_00000001", "layer": "专科", "subject": "物理类"}],
    )
    assert (r.status, r.reason, r.bi) == ("UNMATCH", "U04", None)
    assert r.diagnostics.conflicts == (("B_00000001", ("layer",)),)

    A_std = _std_frame([{"a_pos": 0, "a_row": 2, "major_base": "电子商务", "layer": "本科"}])
    B_std = _std_frame([{"b_pos": 0, "b_id": "B_00000001", "major_base": "电子商务", "layer": "专科"}])
    final = _final_frame([{"a_pos": 0, "a_row": 2, "reason": "U03", "reason_detail": "B_MULTI_USED;REJECTED=B_00000001[A_ROWS=]"}])

    ck = conflict_check.check_pair(A_std, B_std, 0, 0)
    assert not ck.ok and "layer" in ck.unreleased

    _, n_fb = review_fallback.apply_review_fallback(final, A_std, B_std)
    _, n_sec = review_second.apply_second_pass(A_std, B_std, final)
    _, n_last = last_pair.apply_last_pair(A_std, B_std, final)
    _, n_fin = main._final_unique_pair(final, A_std, B_std)
    _, n_sim = sf.run_fallback(
        A_std, B_std, final,
        batch_guard=lambda _s, A, B, aa, ba: [c.ok for c in conflict_check.check_pairs(A, B, aa, ba, scope="claim")],
    )
    assert (n_fb, n_sec, n_last, n_fin, n_sim) == (0, 0, 0, 0, 0)

