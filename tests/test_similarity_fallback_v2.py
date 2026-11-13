# -*- coding: utf-8 -*-
"""t29：R704 通用无序相似度、阈值/争用/残余唯一回归。"""
import pandas as pd
import pytest

import config
import similarity_fallback as sf


def _frames(a_texts, b_texts, statuses=None, a_prof=None, b_prof=None):
    n = len(a_texts); m = len(b_texts)
    A = pd.DataFrame({
        "a_pos": range(n), "school_id": ["S"] * n, "province": ["四川"] * n,
        "major_base": ["英语"] * n, "collect": [False] * n,
        "similarity_text": a_texts,
        "prof_set": [frozenset() for _ in range(n)],
    })
    B = pd.DataFrame({
        "b_pos": range(m), "b_id": [f"B_{i+2:08d}" for i in range(m)],
        "school_id": ["S"] * m, "province": ["四川"] * m,
        "major_base": ["英语"] * m, "collect": [False] * m,
        "similarity_text": b_texts,
        "prof_set": [frozenset() for _ in range(m)],
    })
    final = pd.DataFrame({
        "status": statuses or ["UNMATCH"] * n,
        "bi": [None] * n, "rule": [None] * n, "level": [None] * n,
        "reason": ["U01"] * n, "reason_detail": [()] * n,
        "risk": [()] * n, "assignable": [False] * n,
    })
    return A, B, final


def test_unordered_fragments_and_district_not_confused():
    a = "(成都市金堂县)(招收英语语种考生)(省级公费师范生)"
    correct = "公费师范生;成都市金堂县"
    wrong = "公费师范生;宜宾市高县"
    assert sf.similarity_score(a, correct) > sf.similarity_score(a, wrong)
    assert sf.similarity_score(a, correct) >= 0.20
    # 片段顺序交换不降分
    assert sf.similarity_score(a, correct) == sf.similarity_score(a, "成都市金堂县;公费师范生")
    # 达州渠县不能被宜宾高县同分误选
    a2 = "(达州市渠县)(招收英语语种考生)(省级公费师范生)"
    s_ok = sf.similarity_score(a2, "公费师范生;达州市渠县")
    s_bad = sf.similarity_score(a2, "公费师范生;宜宾市高县")
    assert s_ok > s_bad and s_ok >= 0.20


def test_campus_stripped_but_bare_region_preserved():
    assert sf.similarity_score("(长基计划拔尖班)(办学地点:东海岸校区)", "长基计划拔尖班") == 1.0
    assert sf.similarity_score("(成都市金堂县)(办学地点:东海岸校区)", "成都市金堂县") == 1.0
    assert sf.similarity_score("(成都市金堂县)", "宜宾市高县") < 0.2


def test_threshold_inclusive_and_below_rejected():
    # A 1 个单字 token；B 9 个单字 token、其中 1 个相同 -> Dice=2/(1+9)=0.20
    A, B, final = _frames(["甲"], ["甲;乙;丙;丁;戊;己;庚;辛;壬"])
    assert sf.similarity_score("甲", "甲;乙;丙;丁;戊;己;庚;辛;壬") == 0.2
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 1
    # 10 个 B token、其中 1 个相同 -> 2/11=0.181818
    A2, B2, final2 = _frames(["甲"], ["甲;乙;丙;丁;戊;己;庚;辛;壬;癸"])
    assert sf.similarity_score("甲", "甲;乙;丙;丁;戊;己;庚;辛;壬;癸") < 0.2
    _, n2 = sf.run_fallback(A2, B2, final2, threshold=0.2, gap=0.0)
    assert n2 == 0


def test_highest_wins_then_loser_gets_next():
    # A1/B1=1.0；A2/B1=0.8；A2/B2=0.5
    A, B, final = _frames(["ABC", "ABCD"], ["ABC", "AB"])
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 2
    assert out.iloc[0]["bi"] == "B_00000002"
    assert out.iloc[1]["bi"] == "B_00000003"


def test_strict_tie_stays_review():
    A, B, final = _frames(["ABC"], ["ABC", "ABC"], statuses=["REVIEW"])
    _, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 0
    assert final.iloc[0]["status"] == "REVIEW"


def test_top_hard_conflict_does_not_block_compatible_lower():
    A, B, final = _frames(["ABC"], ["ABC", "AB"])
    # 最高分 B0 被 guard 拒绝，次高 B1 兼容
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0,
                             guard=lambda stage, A, B, a, b: b != 0)
    assert n == 1 and out.iloc[0]["bi"] == "B_00000003"


def test_residual_unique_after_success_and_low_nonempty_not_bypass():
    # A1/B1 有特色成功；A2/B2 双侧无文本 -> 残余唯一
    A, B, final = _frames(["公费师范生;成都市金堂县", ""],
                          ["公费师范生;成都市金堂县", ""])
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 2
    assert out.iloc[1]["rule"] == config.RULE_SIMILARITY
    assert out.iloc[1]["reason_detail"] == "残余唯一"
    # 双方都有低分文本，不得用唯一绕过 20% 下限
    A2, B2, final2 = _frames(["公费师范生;成都市金堂县", "甲"],
                             ["公费师范生;成都市金堂县", "乙"])
    _, n2 = sf.run_fallback(A2, B2, final2, threshold=0.2, gap=0.0)
    assert n2 == 1  # 只有 A1/B1


def test_no_batch_text_fallback_and_already_used_b():
    A, B, final = _frames(["", ""], ["", ""])
    A["batch_name"] = ["本科批"] * 2
    B["batch_name"] = ["本科批"] * 2
    _, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 0
    A2, B2, final2 = _frames(["ABC", "ABC"], ["ABC"])
    final2.loc[0, "status"] = "MATCH"; final2.loc[0, "bi"] = "B_00000002"
    out, n2 = sf.run_fallback(A2, B2, final2, threshold=0.2, gap=0.0)
    assert n2 == 0 and out.iloc[0]["status"] == "MATCH"


def test_threshold_gap_validation():
    A, B, final = _frames(["ABC"], ["ABC"])
    with pytest.raises(ValueError):
        sf.run_fallback(A, B, final, threshold=True, gap=0.0)
    with pytest.raises(ValueError):
        sf.run_fallback(A, B, final, threshold=float("nan"), gap=0.0)
    with pytest.raises(ValueError):
        sf.run_fallback(A, B, final, threshold=0.2, gap=float("inf"))
    with pytest.raises(ValueError):
        sf.run_fallback(A, B, final, threshold=0.2, gap=1.1)

def test_shuffled_rows_same_text_pairs():
    a_texts = ["ABC", "ABCD", "AB"]
    b_texts = ["ABC", "AB", "ABD"]
    A, B, final = _frames(a_texts, b_texts)
    out, _ = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    base = {}
    for i in range(len(A)):
        if out.iloc[i]["bi"]:
            bi = int(out.iloc[i]["bi"].split("_")[-1]) - 2
            base[a_texts[i]] = b_texts[bi]
    # 改变 A/B 行顺序（按文本重排），结果按文本身份一致
    a2_texts = [a_texts[i] for i in (2, 0, 1)]
    b2_texts = [b_texts[i] for i in (1, 2, 0)]
    A2, B2, final2 = _frames(a2_texts, b2_texts)
    out2, _ = sf.run_fallback(A2, B2, final2, threshold=0.2, gap=0.0)
    got = {}
    for i in range(len(A2)):
        if out2.iloc[i]["bi"]:
            bi = int(out2.iloc[i]["bi"].split("_")[-1]) - 2
            got[a2_texts[i]] = b2_texts[bi]
    assert got == base

def test_review_is_eligible_for_similarity():
    A, B, final = _frames(["ABC"], ["ABC"], statuses=["REVIEW"])
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 1 and out.iloc[0]["status"] == "MATCH"

def test_config_defaults_threshold_and_gap():
    assert config.SIMILARITY_THRESHOLD == 0.20
    assert config.SIMILARITY_GAP == 0.0

def test_campus_cleaning_keeps_same_parenthesis_features():
    assert sf.similarity_score("(长基计划拔尖班，办学地点:东海岸校区)", "长基计划拔尖班") == 1.0
    assert sf.similarity_score("(办学地点:东海岸校区)(长基计划拔尖班)", "长基计划拔尖班") == 1.0
    assert sf.similarity_score("长基计划拔尖班;办学地点:东海岸校区", "长基计划拔尖班") == 1.0
    assert sf.similarity_score("(办学地点:东海岸校区，公费师范生)", "公费师范生") == 1.0
    # 裸地区仍保留，不被校园清理吞掉
    assert sf.similarity_score("(成都市金堂县)", "成都市金堂县") == 1.0


def test_empty_similarity_text_does_not_fallback_core():
    assert sf._row_text({"similarity_text": "", "remark_major_core": "旧残留文本"}) == ""
    assert sf._row_text({"similarity_text": None, "remark_major_core": "旧残留文本"}) == ""
    assert sf._row_text({"similarity_text": float("nan"), "remark_major_core": "旧残留文本"}) == ""
    assert sf._row_text({"similarity_text": pd.NA, "remark_major_core": "旧残留文本"}) == ""
    assert sf.score_pair({"similarity_text": "", "remark_major_core": "旧残留文本"},
                         {"similarity_text": "", "remark_major_core": "旧残留文本"}) == 0.0
    # 旧合成帧缺 similarity_text 字段才回退 core
    assert sf.score_pair({"remark_major_core": "旧文本"}, {"remark_major_core": "旧文本"}) == 1.0


def test_punctuation_only_not_valid_and_no_fake_score():
    assert sf._tokens("()；，") == {}
    assert sf._tokens("...") == {}
    assert sf._tokens("---") == {}
    assert sf.similarity_score("()", "；，") == 0.0
    assert sf.similarity_score("...", "---") == 0.0
    assert not sf._has_text("()") and not sf._has_text("；，")
    # 纯标点残余仍允许，但不会产生相似度 MATCH
    A, B, final = _frames(["公费师范生;成都市金堂县", "()"],
                          ["公费师范生;成都市金堂县", "；，"])
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 2 and out.iloc[1]["reason_detail"] == "残余唯一"
