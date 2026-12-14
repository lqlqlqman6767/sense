# -*- coding: utf-8 -*-
"""v3 规则：专业标签单侧为空允许匹配并标 R705；不再淘汰。"""
import pandas as pd

import config
import hard_rules as hr
import hard_rules_pipeline as hrp
import main
import normalizer
import resolver


def test_layer_reads_professional_level_and_normalizes_high_voc():
    A_std = pd.DataFrame({
        "a_pos": [0, 1], "a_row": [2, 3],
        "school_id": ["1", "1"], "province": ["河北", "河北"],
        "major_name": ["a", "b"], "major_base": ["a", "b"],
        "prof_set": [frozenset(), frozenset()], "batch_nature": [None, None],
    })
    B_std = pd.DataFrame({"b_id": ["B_1"], "prof_set": [frozenset()],
                          "batch_nature": [None]})
    A_scope = pd.DataFrame({"专业标签": ["", ""], "批次类型": ["", ""],
                            "专业层次": ["本科", "高职本科"]})
    B_raw = pd.DataFrame({"标签": [""], "批次": [""], "关键字": [""]})
    out, _ = hrp.attach_fields(A_std, B_std, A_scope, B_raw, A_scope)
    assert out["layer"].tolist() == ["本科", "本科"]


def _frame(rows):
    cols = ["layer", "subject", "major_group", "major_code", "remark_mask",
            "batch_nature", "prof_set", "gender"]
    data = {c: [r.get(c) for r in rows] for c in cols}
    data["remark_mask"] = [int(r.get("remark_mask", 0)) for r in rows]
    return pd.DataFrame(data, dtype=object)


def test_layer_conflict_is_hard():
    A = _frame([{"layer": "本科"}])
    B = _frame([{"layer": "专科"}])
    s = resolver.compare_edges(A, B, [0], [0])
    assert s["layer"][0] == resolver.CONFLICT
    assert bool(s["hard_conflict"][0]) is True
    assert "layer" in (s["conflicts"][0] or ())


def test_gender_hard_and_weak():
    A = _frame([{"gender": "男"}, {"gender": "原则上男"}])
    B = _frame([{"gender": "女"}, {"gender": "女"}])
    s = resolver.compare_edges(A, B, [0, 1], [0, 1])
    assert bool(s["gender_hard"][0]) is True
    assert bool(s["gender_weak"][0]) is False
    assert bool(s["gender_hard"][1]) is False
    assert bool(s["gender_weak"][1]) is True


def test_keyword_group_mutual_exclusion_is_hard():
    extras = normalizer.get_tag_extras()
    gname, _gmask, members = next(g for g in extras.groups if len(g[2]) >= 2)
    names = list(extras.tag_names)
    m1 = 1 << names.index(members[0])
    m2 = 1 << names.index(members[1])
    A = _frame([{"remark_mask": m1}])
    B = _frame([{"remark_mask": m2}])
    s = resolver.compare_edges(A, B, [0], [0])
    assert bool(s["hard_conflict"][0]) is True
    assert any("关键词组" in str(n) for n in (s["conflicts"][0] or ()))


def test_prof_category_v3():
    assert hr.prof_category(frozenset(), frozenset()) == "both_empty"
    assert hr.prof_category(frozenset({"师范"}), frozenset()) == "one_empty"
    # 2026-12-09：B 有标签、A 无标签 -> 不配
    assert hr.prof_category(frozenset(), frozenset({"师范"})) == "eliminate"
    assert hr.prof_category(frozenset({"师范"}), frozenset({"师范", "中外合作"})) == "consistent"
    assert hr.prof_category(frozenset({"师范"}), frozenset({"中外合作"})) == "eliminate"
    assert hr.prof_pref(frozenset({"师范"}), frozenset({"师范"})) == 3
    assert hr.prof_pref(frozenset({"师范"}), frozenset({"师范", "国家专项"})) == 2
    assert hr.prof_pref(frozenset(), frozenset()) == 1
    assert hr.prof_pref(frozenset({"师范"}), frozenset()) == 0


def test_mark_r705_for_one_side_empty():
    A_std = pd.DataFrame({"a_pos": [0], "prof_set": [frozenset({"免费医学"})]})
    B_std = pd.DataFrame({"b_id": ["B_00000002"], "prof_set": [frozenset()]})
    final = pd.DataFrame({
        "a_pos": [0], "status": ["MATCH"], "bi": ["B_00000002"],
        "rule": ["R101"], "level": ["NORMAL"], "reason": [None],
        "reason_detail": [""], "risk": [()], "assignable": [True],
    })
    out = main._mark_r705(final, A_std, B_std)
    row = out.iloc[0]
    assert row["rule"] == config.RULE_STAGE2
    assert row["level"] == "WEAK"
    assert config.RISK_PROF_EMPTY in row["risk"]
    assert row["reason_detail"] == config.RISK_PROF_EMPTY


def test_mark_r705_skips_both_empty_and_both_nonempty():
    A_std = pd.DataFrame({"a_pos": [0, 1],
                          "prof_set": [frozenset(), frozenset({"师范"})]})
    B_std = pd.DataFrame({"b_id": ["B_1", "B_2"],
                          "prof_set": [frozenset(), frozenset({"师范"})]})
    final = pd.DataFrame({
        "a_pos": [0, 1], "status": ["MATCH", "MATCH"], "bi": ["B_1", "B_2"],
        "rule": ["R101", "R101"], "level": ["NORMAL", "NORMAL"],
        "reason": [None, None], "reason_detail": ["", ""],
        "risk": [(), ()], "assignable": [True, True],
    })
    out = main._mark_r705(final, A_std, B_std)
    assert out["rule"].tolist() == ["R101", "R101"]
