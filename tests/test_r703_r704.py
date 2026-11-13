# -*- coding: utf-8 -*-
"""R703 / R704 后置配对的单元测试（合成帧，不读真实数据）。"""
import types

import pandas as pd

import config
import main
import similarity_fallback


def _final():
    return pd.DataFrame({
        "status": ["UNMATCH"], "bi": [None], "rule": [None], "level": [None],
        "reason": ["U01"], "reason_detail": [()], "risk": [()], "assignable": [False],
    })


def test_r703_apply_weak_marks_prof_empty():
    A_std = pd.DataFrame({
        "a_pos": [0], "a_row": [2],
        "prof_set": [frozenset()], "batch_nature": [None],
    })
    B_std = pd.DataFrame({
        "b_id": ["B_00000002"], "prof_set": [frozenset({"中外合作"})],
        "batch_nature": ["普通类"],
    })
    res = types.SimpleNamespace(pairs=pd.DataFrame(
        [{"a_pos": 0, "b_pos": 0, "b_id": "B_00000002", "released": ()}]))
    final, n = main._apply_claim(_final(), A_std, B_std, res)
    assert n == 1
    row = final.iloc[0]
    assert row["status"] == "MATCH"
    assert row["rule"] == config.RULE_UNIQUE_CLAIM
    assert row["level"] == "WEAK"
    assert config.RISK_PROF_EMPTY in row["risk"]
    assert row["reason_detail"] == "专业标签为空"


def test_r704_pairs_identical_remark_as_weak():
    keys = {"school_id": ["1"], "province": ["河北"],
            "major_base": ["法学"], "collect": [False]}
    A_std = pd.DataFrame({**keys, "a_pos": [0], "a_row": [2],
                          "remark_major_core": ["中外合作办学"], "batch_name": [None],
                          "prof_set": [frozenset()]})
    B_std = pd.DataFrame({**keys, "b_pos": [0], "b_id": ["B_00000002"],
                          "remark_major_core": ["中外合作办学"], "batch_name": [None],
                          "prof_set": [frozenset({"中外合作"})]})
    final, n = similarity_fallback.run_fallback(A_std, B_std, _final())
    assert n == 1
    row = final.iloc[0]
    assert row["status"] == "MATCH"
    assert row["rule"] == config.RULE_SIMILARITY
    assert row["level"] == "WEAK"
    assert config.RISK_PROF_EMPTY in row["risk"]


def test_r704_requires_gap_between_top_two():
    keys = {"school_id": ["1", "1"], "province": ["河北", "河北"],
            "major_base": ["法学", "法学"], "collect": [False, False]}
    A_std = pd.DataFrame({"school_id": ["1"], "province": ["河北"],
                          "major_base": ["法学"], "collect": [False],
                          "a_pos": [0], "a_row": [2],
                          "remark_major_core": ["中外合作办学"], "batch_name": [None],
                          "prof_set": [frozenset()]})
    B_std = pd.DataFrame({**keys, "b_pos": [0, 1],
                          "b_id": ["B_00000002", "B_00000003"],
                          "remark_major_core": ["中外合作办学", "中外合作办学"],
                          "batch_name": [None, None],
                          "prof_set": [frozenset(), frozenset()]})
    final, n = similarity_fallback.run_fallback(A_std, B_std, _final(),
                                                threshold=0.9, gap=0.1)
    assert n == 0
    assert final.iloc[0]["status"] == "UNMATCH"


def test_r704_respects_guard():
    keys = {"school_id": ["1"], "province": ["河北"],
            "major_base": ["法学"], "collect": [False]}
    A_std = pd.DataFrame({**keys, "a_pos": [0], "a_row": [2],
                          "remark_major_core": ["中外合作办学"], "batch_name": [None],
                          "prof_set": [frozenset()]})
    B_std = pd.DataFrame({**keys, "b_pos": [0], "b_id": ["B_00000002"],
                          "remark_major_core": ["中外合作办学"], "batch_name": [None],
                          "prof_set": [frozenset({"中外合作"})]})
    final, n = similarity_fallback.run_fallback(
        A_std, B_std, _final(), guard=lambda *a, **k: False)
    assert n == 0
