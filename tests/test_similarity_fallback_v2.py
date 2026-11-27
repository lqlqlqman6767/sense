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
    assert config.SIMILARITY_THRESHOLD == 0.000001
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

def test_tie_uses_label_evidence_not_row_or_bid():
    A, B, final = _frames(["ABC"], ["ABC", "ABC"])
    A["prof_set"] = [frozenset()]
    B["prof_set"] = [frozenset({"地方专项"}), frozenset()]
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 1
    assert out.iloc[0]["bi"] == "B_00000003"  # 双方空标签优于单侧空


def test_text_score_still_beats_label_evidence():
    A, B, final = _frames(["ABC"], ["ABC", "AB"])
    A["prof_set"] = [frozenset()]
    # 文本更高的 B0 即使标签单侧空，也不能被文本较低的 B1 反超
    B["prof_set"] = [frozenset({"地方专项"}), frozenset()]
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 1 and out.iloc[0]["bi"] == "B_00000002"

def test_no_text_a_pairs_only_same_existence_b():
    # A 无文本；两条 B 都无文本 -> 双方都无备注，可凭标签/证据唯一
    A, B, final = _frames([""], ["", ""])
    A["prof_set"] = [frozenset()]
    B["prof_set"] = [frozenset({"地方专项"}), frozenset()]
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 1 and out.iloc[0]["bi"] == "B_00000003"
    # A 无文本但所有 B 都有关键字：不得凭空选
    A2, B2, final2 = _frames([""], ["ABC", "DEF"])
    _, n2 = sf.run_fallback(A2, B2, final2, threshold=0.2, gap=0.0)
    assert n2 == 0


def test_no_text_a_single_empty_b_pairs():
    A, B, final = _frames([""], [""])
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0)
    assert n == 1 and out.iloc[0]["reason_detail"] == "备注存在性一致"


# ---- 对抗性回归：无备注兜底必须“双方互相唯一”，不得按行序抢占 ----
def _detail_frames(a, b):
    """a/b: list of dict(text, subject, prof, major, group, batch)。"""
    A = pd.DataFrame({
        "a_pos": range(len(a)),
        "school_id": [x.get("school", "S") for x in a],
        "province": ["广东"] * len(a),
        "major_base": [x.get("major", "法学") for x in a],
        "collect": [False] * len(a),
        "subject": [x.get("subject", "历史") for x in a],
        "prof_set": [frozenset(x.get("prof", [])) for x in a],
        "major_group": [x.get("group") for x in a],
        "batch_nature": [x.get("batch") for x in a],
        "layer": [None] * len(a),
        "keyword_mask": [0] * len(a),
        "remark_mask": [0] * len(a),
        "remark_struct_score": [0] * len(a),
        "remark_struct_penalty": [0] * len(a),
        "similarity_text": [x.get("text", "") for x in a],
    })
    B = pd.DataFrame({
        "b_pos": range(len(b)),
        "b_id": [f"B_{i + 2:08d}" for i in range(len(b))],
        "school_id": [x.get("school", "S") for x in b],
        "province": ["广东"] * len(b),
        "major_base": [x.get("major", "法学") for x in b],
        "collect": [False] * len(b),
        "subject": [x.get("subject", "历史") for x in b],
        "prof_set": [frozenset(x.get("prof", [])) for x in b],
        "major_group": [x.get("group") for x in b],
        "batch_nature": [x.get("batch") for x in b],
        "layer": [None] * len(b),
        "keyword_mask": [0] * len(b),
        "remark_mask": [0] * len(b),
        "remark_struct_score": [0] * len(b),
        "remark_struct_penalty": [0] * len(b),
        "similarity_text": [x.get("text", "") for x in b],
    })
    final = pd.DataFrame({
        "status": ["REVIEW"] * len(a), "bi": [None] * len(a), "rule": [None] * len(a),
        "level": [None] * len(a), "reason": ["U02"] * len(a),
        "reason_detail": [()] * len(a), "risk": [()] * len(a), "assignable": [False] * len(a),
    })
    return A, B, final


def _hard_guard(stage, A, B, a, b):
    ar, br = A.iloc[a], B.iloc[b]
    for col in ("subject", "major_group", "batch_nature"):
        x, y = ar.get(col), br.get(col)
        if x is not None and y is not None and str(x) != str(y):
            return False
    return True


def _run_detail(a, b):
    A, B, final = _detail_frames(a, b)
    out, n = sf.run_fallback(A, B, final, threshold=0.2, gap=0.0, guard=_hard_guard)
    return out, n


NT = {"text": ""}


def test_no_text_two_a_one_b_stays_review():
    # 2 条无备注 A 争 1 条无备注 B：不能按行序给第一条
    _, n = _run_detail([NT, NT], [NT])
    assert n == 0


def test_no_text_two_a_two_b_stays_review():
    _, n = _run_detail([NT, NT], [NT, NT])
    assert n == 0


def test_no_text_one_a_two_b_stays_review():
    _, n = _run_detail([NT], [NT, NT])
    assert n == 0


def test_no_text_cross_major_and_label_rejected():
    # 跨专业、跨专业标签都不能互配
    _, n1 = _run_detail([NT], [{"text": "", "major": "行政管理"}])
    assert n1 == 0
    _, n2 = _run_detail([NT], [{"text": "", "prof": ["地方专项"]}])
    assert n2 == 0


def test_no_text_hard_conflict_rejected():
    _, n1 = _run_detail([{"text": "", "subject": "历史"}], [{"text": "", "subject": "物理"}])
    assert n1 == 0
    _, n2 = _run_detail([{"text": "", "group": "202"}], [{"text": "", "group": "208"}])
    assert n2 == 0
    _, n3 = _run_detail([{"text": "", "batch": "普通类"}], [{"text": "", "batch": "提前批"}])
    assert n3 == 0


def test_no_text_a_with_text_b_not_forced():
    # A 有备注、B 无备注：没有证据，不硬配
    _, n = _run_detail([{"text": "甲"}], [{"text": ""}])
    assert n == 0
