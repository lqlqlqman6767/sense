# -*- coding: utf-8 -*-
"""2026-12-09 问题评估与修复回归测试。

覆盖：
1. 问题 #1：U02 并列组进入全局延迟接受分配（排序位+相似度竞争、组内不降级抢低分、
   同最高分保持 U02、顺序无关性、sim_fn=None 兼容、弱冲突仍拦截）。
2. 问题 #4：B 表 `是否征集` 列识别与全链路隔离（normalize_b / conflict_check /
   所有补救通道均不放行征集↔非征集错配）。
3. 代码审计与性能修复：冲突释放真实相似度文案、calamine 内存溢出自动回退 openpyxl、
   similarity_fallback batch_guard 等价性与前置 R704 残余唯一衔接、分省专业标签为空告警。
"""
import dataclasses
from pathlib import Path

import pandas as pd
import pytest

import config
import conflict_check
import global_check
import loader
import main
import normalizer
import resolver
import similarity_fallback as sf
from errors import InputError
from factories import make_a_batch_table, make_a_table, make_b_table, make_province_batch_df

BASE = {"school_id": "1001", "province": "湖北", "major_name": "工科试验班"}


def _res(a, cands, a_pos, a_row):
    return dataclasses.replace(resolver.resolve_one(a, cands), a_pos=a_pos, a_row=a_row)


# ============================================================
# 1. 问题 #1：并列 U02 进场 + 相似度竞争
# ============================================================


def test_u02_tied_group_enters_allocation_and_blocks_stealer():
    """北京化工大学场景：U02 未来生物科技进场后赢下 B_future，阻断高校专项回退抢占。"""
    # A0: 普通类生物与医药，首选 B_bio
    a_bio = {**BASE, "layer": "本科", "subject": "物理类", "prof_set": frozenset()}
    # A1: 高校专项生物与医药，首选 B_bio（被 A0 抢走），次选并列组含 B_future/B_mat
    a_spec = {**BASE, "layer": "本科", "subject": "物理类", "prof_set": frozenset({"高校专项"})}
    # A2: 普通类未来生物科技，首选就是并列组 [B_future, B_mat] -> 原为 U02
    a_future = {**BASE, "layer": "本科", "subject": "物理类", "prof_set": frozenset()}

    b_bio = {"b_id": "B_bio", "layer": "本科", "subject": "物理类", "prof_set": frozenset(), "remark_mask": 1}
    b_future = {"b_id": "B_future", "layer": "本科", "subject": "物理类", "prof_set": frozenset()}
    b_mat = {"b_id": "B_mat", "layer": "本科", "subject": "物理类", "prof_set": frozenset()}

    r0 = _res({**a_bio, "remark_mask": 1}, [b_bio, b_future, b_mat], 0, 2)
    r1 = _res({**a_spec, "remark_mask": 1}, [b_bio, b_future, b_mat], 1, 3)
    r2 = _res(a_future, [b_future, b_mat], 2, 4)
    assert r2.status == "REVIEW" and r2.reason == "U02"

    sims = {
        (0, "B_bio"): 0.30, (0, "B_future"): 0.0, (0, "B_mat"): 0.0,
        (1, "B_bio"): 0.25, (1, "B_future"): 0.0625, (1, "B_mat"): 0.0,
        (2, "B_future"): 0.3125, (2, "B_mat"): 0.0,
    }
    out, stats = global_check.allocate([r0, r1, r2], None, sim_fn=lambda a, b: sims.get((a, b), 0.0))

    assert (out[0].status, out[0].bi) == ("MATCH", "B_bio")
    assert (out[1].status, out[1].reason, out[1].bi) == ("REVIEW", "U03", None)
    assert (out[2].status, out[2].bi, out[2].rule, out[2].level) == (
        "MATCH", "B_future", config.RULE_SIMILARITY, "WEAK"
    )
    assert config.RISK_WEAK in out[2].risk
    assert "并列组相似度0.312500" in out[2].reason_detail
    assert stats.participants == 3


def test_u02_sim_competition_prefers_higher_sim_over_both_empty_prof():
    """西华师大场景：两侧同为并列组相似度破平时，高相似度(0.90)必须战胜低相似度(0.10)，
    即使低相似度侧因 A/B 专业标签均空而拥有更高的 prof_pref。"""
    a_real = {**BASE, "layer": "本科", "subject": "物理类", "prof_set": frozenset({"地方公费师范生"})}
    a_noise = {**BASE, "layer": "本科", "subject": "物理类", "prof_set": frozenset()}
    b1 = {"b_id": "B_1", "layer": "本科", "subject": "物理类", "prof_set": frozenset()}
    b2 = {"b_id": "B_2", "layer": "本科", "subject": "物理类", "prof_set": frozenset()}

    r_real = _res(a_real, [b1, b2], 0, 2)
    r_noise = _res(a_noise, [b1, b2], 1, 3)
    assert r_real.reason == "U02" and r_noise.reason == "U02"

    sims = {(0, "B_1"): 0.90, (0, "B_2"): 0.40, (1, "B_1"): 0.10, (1, "B_2"): 0.0}
    out, _ = global_check.allocate([r_real, r_noise], None, sim_fn=lambda a, b: sims.get((a, b), 0.0))
    assert (out[0].status, out[0].bi) == ("MATCH", "B_1")
    assert (out[1].status, out[1].reason, out[1].bi) == ("REVIEW", "U03", None)


def test_structured_unique_beats_sim_broken_tie():
    """结构化唯一匹配（broken_by_sim=False）应严优先于并列组相似度破平（broken_by_sim=True）。"""
    a_unique = {**BASE, "layer": "本科", "subject": "物理类", "major_code": "01"}
    a_tied = {**BASE, "layer": "本科", "subject": "物理类", "major_code": None}
    b1 = {"b_id": "B_1", "layer": "本科", "subject": "物理类", "major_code": "01"}
    b2 = {"b_id": "B_2", "layer": "本科", "subject": "物理类", "major_code": "02"}

    r_u = _res(a_unique, [b1, b2], 0, 2)
    r_t = _res(a_tied, [b1, b2], 1, 3)
    assert r_u.status == "MATCH" and r_t.reason == "U02"

    sims = {(0, "B_1"): 0.10, (0, "B_2"): 0.0, (1, "B_1"): 0.90, (1, "B_2"): 0.0}
    out, _ = global_check.allocate([r_u, r_t], None, sim_fn=lambda a, b: sims.get((a, b), 0.0))
    assert (out[0].status, out[0].bi) == ("MATCH", "B_1")
    assert out[1].bi != "B_1"


def test_u02_tied_group_does_not_cascade_to_lower_sim_in_same_group():
    """阜阳师大保护：并列组 G0 内最高分候选被抢走后，不顺位抢同组次低分候选，而是推进到 G1。"""
    a_plain = {**BASE, "layer": "本科", "subject": "物理类", "prof_set": frozenset()}
    a_spec = {**BASE, "layer": "本科", "subject": "物理类", "prof_set": frozenset({"地方专项"})}

    b_norm = {"b_id": "B_norm", "layer": "本科", "subject": "物理类", "prof_set": frozenset()}
    b_tibet = {"b_id": "B_tibet", "layer": "本科", "subject": "物理类", "prof_set": frozenset()}
    # B_spec 缺 layer 所以落在 G1，但专业标签精准一致
    b_spec = {"b_id": "B_spec", "layer": None, "subject": "物理类", "prof_set": frozenset({"地方专项"})}

    r_plain = _res(a_plain, [b_norm, b_tibet], 0, 2)
    r_spec = _res(a_spec, [b_norm, b_tibet, b_spec], 1, 3)

    sims = {
        (0, "B_norm"): 0.60, (0, "B_tibet"): 0.10,
        (1, "B_norm"): 0.40, (1, "B_tibet"): 0.25, (1, "B_spec"): 0.80,
    }
    out, _ = global_check.allocate([r_plain, r_spec], None, sim_fn=lambda a, b: sims.get((a, b), 0.0))
    assert (out[0].status, out[0].bi) == ("MATCH", "B_norm")
    assert (out[1].status, out[1].bi, out[1].fallback) == ("MATCH", "B_spec", True)


def test_u02_tied_at_top_sim_stays_review_u02():
    """并列组内最高相似度仍有多个 B 并列时，继续输出 REVIEW/U02，绝不按 ID 破平。"""
    a = {**BASE, "layer": "本科", "subject": "物理类"}
    b1 = {"b_id": "B_1", "layer": "本科", "subject": "物理类"}
    b2 = {"b_id": "B_2", "layer": "本科", "subject": "物理类"}
    r = _res(a, [b1, b2], 0, 2)
    out, _ = global_check.allocate([r], None, sim_fn=lambda _a, _b: 0.35)
    assert (out[0].status, out[0].reason, out[0].bi) == ("REVIEW", "U02", None)
    assert "B_1" in out[0].reason_detail and "B_2" in out[0].reason_detail


def test_u02_allocation_order_invariant():
    """输入顺序打乱后，延迟接受分配结果按 a_row 严格一致。"""
    a1 = {**BASE, "layer": "本科", "subject": "物理类", "prof_set": frozenset({"地方公费师范生"})}
    a2 = {**BASE, "layer": "本科", "subject": "物理类", "prof_set": frozenset()}
    b1 = {"b_id": "B_1", "layer": "本科", "subject": "物理类", "prof_set": frozenset()}
    b2 = {"b_id": "B_2", "layer": "本科", "subject": "物理类", "prof_set": frozenset()}

    r1 = _res(a1, [b1, b2], 0, 10)
    r2 = _res(a2, [b1, b2], 1, 20)
    sim_by_row = {
        (0, "B_1"): 0.80, (0, "B_2"): 0.20,
        (1, "B_1"): 0.30, (1, "B_2"): 0.70,
    }
    out_fwd, _ = global_check.allocate([r1, r2], None, sim_fn=lambda a, b: sim_by_row[(a, b)])
    out_rev, _ = global_check.allocate([r2, r1], None, sim_fn=lambda a, b: sim_by_row[(a, b)])
    map_fwd = {r.a_row: (r.status, r.bi, r.rule) for r in out_fwd}
    map_rev = {r.a_row: (r.status, r.bi, r.rule) for r in out_rev}
    assert map_fwd == map_rev == {10: ("MATCH", "B_1", config.RULE_SIMILARITY), 20: ("MATCH", "B_2", config.RULE_SIMILARITY)}


def test_allocate_sim_fn_none_keeps_legacy_u02_behavior():
    """sim_fn=None 时，U02 不进入参与者集合，保持向后兼容。"""
    a = {**BASE, "layer": "本科"}
    b1 = {"b_id": "B_1", "layer": "本科"}
    b2 = {"b_id": "B_2", "layer": "本科"}
    r = _res(a, [b1, b2], 0, 2)
    out, stats = global_check.allocate([r], None, sim_fn=None)
    assert stats.participants == 0
    assert (out[0].status, out[0].reason) == ("REVIEW", "U02")


def test_u02_weak_conflict_still_stays_review():
    """带性别弱冲突的 U02 即使传入 sim_fn，也绝不能变成 MATCH。"""
    a = {**BASE, "layer": "本科", "gender": "原则上男"}
    b1 = {"b_id": "B_1", "layer": "本科", "gender": "女"}
    b2 = {"b_id": "B_2", "layer": "本科", "gender": "女"}
    r = _res(a, [b1, b2], 0, 2)
    out, _ = global_check.allocate([r], None, sim_fn=lambda _a, b: 0.9 if b == "B_1" else 0.1)
    assert (out[0].status, out[0].reason, out[0].bi) == ("REVIEW", "U02", None)
    assert "弱冲突" in out[0].reason_detail


# ============================================================
# 2. 问题 #4：`是否征集` 列识别与全链路隔离
# ============================================================


@pytest.mark.parametrize("raw,expected", [
    (1, True), (1.0, True), ("1", True), ("1.0", True), ("是", True), ("true", True), ("YES", True),
    (0, False), (0.0, False), ("0", False), ("否", False), ("false", False), ("", False), (None, False), (float("nan"), False),
])
def test_is_collect_flag_values(raw, expected):
    assert normalizer.is_collect_flag(raw) is expected


def test_normalize_b_reads_is_collect_column_when_batch_empty():
    """B 表批次为空但 `是否征集=1` 时，必须识别为 collect=True。"""
    B = make_b_table([
        {"major_name": "计算机科学与技术", "batch": None},
        {"major_name": "计算机科学与技术", "batch": None},
    ])
    B[config.B_COLLECT_COLUMN] = [1, 0]
    B = loader.assign_b_ids(B)
    B_std, _ = normalizer.normalize_b(B, {})
    assert list(B_std["collect"]) == [True, False]


def _std_frame(rows):
    base = {k: None for k in resolver._RESOLVE_ONE_DEFAULTS}
    base.update({
        "school_id": "1", "province": "河北", "major_base": "法学",
        "collect": False, "layer": "本科", "subject": "物理类",
        "batch_nature": None, "prof_set": frozenset(), "gender": None,
        "remark_mask": 0, "major_name_mask": 0, "keyword_mask": 0,
        "remark_major_core": "", "similarity_text": "",
    })
    out = []
    for r in rows:
        item = dict(base)
        item.update(r)
        out.append(item)
    return pd.DataFrame(out, dtype=object)


def test_conflict_check_blocks_collect_mismatch():
    """conflict_check 无论 standard 还是 claim 档位均不可放行征集不一致。"""
    A = _std_frame([{"collect": False}])
    B = _std_frame([{"collect": True}])
    for scope in ("standard", "claim"):
        res = conflict_check.check_pairs(A, B, [0], [0], scope=scope)
        assert not res[0].ok
        assert "是否征集" in res[0].unreleased


def test_end_to_end_collect_b_never_matches_normal_a(tmp_path):
    """端到端：普通 A 与 `是否征集=1`(空批次) 的 B 永不匹配；同时同组普通 B 不再被征集 B 拖成 U02。"""
    a_batch = make_a_batch_table([("130000", "2026", "本科批", "14")])
    prov_list = make_province_batch_df([("130000", "本科批")])
    A = make_a_table([
        {"major_name": "民政服务与管理", "batch": "14", "subject": "物理类"},
        {"major_name": "家庭教育", "batch": "14", "subject": "物理类"},
    ])
    B = make_b_table([
        {"major_name": "民政服务与管理", "batch": None, "subject": "物理类", "layer_primary": "本科", "remark_major": "征集"},
        {"major_name": "家庭教育", "batch": None, "subject": "物理类", "layer_primary": "本科", "remark_major": "征集"},
        {"major_name": "家庭教育", "batch": None, "subject": "物理类", "layer_primary": "本科", "remark_major": None},
    ])
    B[config.B_COLLECT_COLUMN] = [1, 1, 0]
    B = loader.assign_b_ids(B)
    outcome = main.run_matching(A, B, a_batch, prov_list, output_dir=tmp_path)
    fin = outcome.final
    # 第 0 条 A 只有征集 B -> 必须 UNMATCH（不可被任何补救通道误配）
    assert fin.loc[0, "status"] == "UNMATCH"
    assert fin.loc[0, "bi"] is None
    # 第 1 条 A 有 1 条征集 B + 1 条普通 B -> 征集 B 被硬隔离，直接 MATCH 到普通 B（B_00000003）
    assert fin.loc[1, "status"] == "MATCH"
    assert fin.loc[1, "bi"] == B.iloc[2]["b_id"]


# ============================================================
# 3. 代码审计与性能修复回归
# ============================================================


def test_reassign_released_logs_actual_picked_similarity():
    """修复 main._reassign_released_by_similarity 遗留变量 score 写死 0.000000 的 bug。"""
    A_std = _std_frame([
        {"a_pos": 0, "major_base": "英语", "batch_nature": "普通类",
         "similarity_text": "国际商务方向"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_1", "major_base": "英语",
         "similarity_text": "国际商务方向"},
        {"b_pos": 1, "b_id": "B_2", "major_base": "英语",
         "similarity_text": "完全无关文本"},
    ])
    final = pd.DataFrame([{
        "a_pos": 0, "a_row": 2, "status": "REVIEW", "bi": None, "rule": None, "level": None,
        "reason": "U03", "risk": (), "reason_detail": "B_MULTI_USED", "assignable": False, "fallback": False,
    }])
    out, added = main._reassign_released_by_similarity(final, A_std, B_std)
    assert added == 1
    assert out.at[0, "bi"] == "B_1"
    assert out.at[0, "reason_detail"] == "冲突释放相似度1.000000"


def test_loader_calamine_oom_falls_back_to_openpyxl(tmp_path, monkeypatch, capsys):
    """calamine 触发 MemoryError / memory allocation 异常时自动回退 openpyxl 并告警。"""
    xlsx = tmp_path / "sample.xlsx"
    pd.DataFrame({"院校": ["测试大学"], "专业": ["法学"]}).to_excel(xlsx, index=False)

    real_read_excel = pd.read_excel
    calls = []

    def fake_read_excel(path, **kwargs):
        calls.append(kwargs.get("engine"))
        if kwargs.get("engine") == "calamine":
            raise RuntimeError("memory allocation of 1073741824 bytes failed")
        return real_read_excel(path, **kwargs)

    monkeypatch.setattr(loader.pd, "read_excel", fake_read_excel)
    df = loader.read_table(xlsx, 0)
    assert calls == ["calamine", "openpyxl"]
    assert len(df) == 1
    assert "自动回退 openpyxl" in capsys.readouterr().out


def test_similarity_fallback_batch_guard_and_residual_seeds_prev_r704():
    """batch_guard 与 guard 等价，且前置 allocate 产生的 R704 匹配可衔接残余唯一。"""
    A_std = pd.DataFrame([
        {"a_pos": 0, "school_id": "1", "province": "北京", "major_base": "电气工程", "collect": False,
         "subject": "综合", "prof_set": frozenset(), "similarity_text": "智能电网"},
        {"a_pos": 1, "school_id": "1", "province": "北京", "major_base": "电气工程", "collect": False,
         "subject": "综合", "prof_set": frozenset(), "similarity_text": "主校区"},
    ])
    B_std = pd.DataFrame([
        {"b_pos": 0, "b_id": "B_smart", "school_id": "1", "province": "北京", "major_base": "电气工程", "collect": False,
         "subject": "综合", "prof_set": frozenset(), "similarity_text": "智能电网"},
        {"b_pos": 1, "b_id": "B_plain", "school_id": "1", "province": "北京", "major_base": "电气工程", "collect": False,
         "subject": "综合", "prof_set": frozenset(), "similarity_text": ""},
    ])
    # A0 已在 allocate 靠并列组相似度(R704)匹配到 B_smart，A1 仍为 REVIEW
    final = pd.DataFrame([
        {"a_pos": 0, "a_row": 2, "status": "MATCH", "bi": "B_smart", "rule": config.RULE_SIMILARITY,
         "level": "WEAK", "reason": None, "risk": (), "reason_detail": "并列组相似度1.000000",
         "assignable": True, "fallback": False},
        {"a_pos": 1, "a_row": 3, "status": "REVIEW", "bi": None, "rule": None,
         "level": None, "reason": "U02", "risk": (), "reason_detail": "TIED=B_plain,B_smart",
         "assignable": False, "fallback": False},
    ])
    out_g, n_g = sf.run_fallback(A_std, B_std, final, guard=lambda *_args: True)
    out_bg, n_bg = sf.run_fallback(
        A_std, B_std, final,
        batch_guard=lambda _st, _A, _B, a_arr, _b_arr: [True] * len(a_arr),
    )
    assert n_g == n_bg == 1
    assert out_g.at[1, "bi"] == out_bg.at[1, "bi"] == "B_plain"
    assert out_g.at[1, "reason_detail"] == out_bg.at[1, "reason_detail"] == "残余唯一"


def test_per_province_empty_prof_warning(tmp_path, capsys):
    """某省 B 有专业标签但 A 该省专业标签全空（而其他省 A 有标签）时，输出分省告警。"""
    a_batch = make_a_batch_table([
        ("130000", "2026", "本科批", "14"),
        ("520000", "2026", "本科批", "14"),
    ])
    prov_list = make_province_batch_df([("130000", "本科批"), ("520000", "本科批")])
    A = make_a_table([
        {"province": "130000", "major_name": "法学", "batch": "14", "subject": "物理类"},
        {"province": "520000", "major_name": "法学", "batch": "14", "subject": "物理类"},
    ])
    A["专业标签"] = ["中外合作", None]
    B = make_b_table([
        {"province": "河北", "major_name": "法学", "batch": None, "subject": "物理类", "layer_primary": "本科"},
        {"province": "贵州", "major_name": "法学", "batch": None, "subject": "物理类", "layer_primary": "本科"},
    ])
    B[config.B_PROF_COLUMN] = ["中外合作", "中外合作"]
    B = loader.assign_b_ids(B)
    main.run_matching(A, B, a_batch, prov_list, output_dir=tmp_path)
    out = capsys.readouterr().out
    assert "贵州(1行)" in out and "本次匹配范围内" in out and "全为空" in out


# ============================================================
# 4. 2026-12-09 二轮深修：冲突释放反抢 / 1对多 / 同局部泛词伪破平
# ============================================================


def test_tuition_stripped_from_similarity_score():
    """纯学费数字不稀释相似度（阜阳师大场景：(5720元/年)(师范) vs 师范 = 1.0）。"""
    assert sf.similarity_score("(5720元/年)(师范)", "师范") == 1.0
    assert not sf._has_text("(5000元)")


def test_has_multi_b_tie_catches_one_to_many_but_keeps_exact_class():
    """首都师大 1 对多区名必拦；湖南一师 润之英才班(0.80) 不被 2 字泛词 师范(0.25) 误拦。"""
    a_multi = "(免收学费,地方农村专项,只招收户籍和学籍均在门头沟区、房山区、通州区、顺义区、昌平区、大兴区)"
    b_multi = ["师范;双培;门头沟区", "师范;双培;房山区", "师范;双培;通州区"]
    assert sf.has_multi_b_tie(a_multi, b_multi) is True

    a_shuangpei = "(双培计划,各区名额分配:东城区1人,西城区1人,石景山区1人,门头沟区1人)"
    b_shuangpei = ["师范;双培;东城区", "师范;双培;石景山区", "师范;双培;门头沟区"]
    assert sf.has_multi_b_tie(a_shuangpei, b_shuangpei) is True

    # 湖南第一师范学院：润之英才班(0.80) vs 师范(0.25) 差距悬殊，不得误拦
    assert sf.has_multi_b_tie("(润之英才班)(师范类)", ["润之英才班", "师范"]) is False

    # 兰州城市学院：建档立卡专项对 藏区专项 / 民族专项 仅命中相同局部泛词 {专项} -> 判并列
    assert sf.has_multi_b_tie("(建档立卡专项)", ["藏区专项", "民族专项;不区分民族成分，面向积石山县"]) is True


def test_reassign_released_blocks_low_sim_both_empty_eviction_sichuan_case():
    """四川师大场景：both_empty 低分 U03(乐山市马边县 0.10) 绝不能顶掉高分 MATCH(眉山市仁寿县 0.4762)。"""
    A_std = _std_frame([
        {"a_pos": 0, "major_base": "数学与应用数学", "prof_set": frozenset({"地方公费师范生"}),
         "similarity_text": "(眉山市仁寿县)(省级公费师范生)(遂宁校区就读)"},
        {"a_pos": 1, "major_base": "数学与应用数学", "prof_set": frozenset(),
         "similarity_text": "(乐山市马边县)(地方优师计划)(遂宁校区就读)"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_renshou", "major_base": "数学与应用数学", "prof_set": frozenset(),
         "similarity_text": "眉山市仁寿县"},
    ])
    final = pd.DataFrame([
        {"a_pos": 0, "a_row": 2, "status": "MATCH", "bi": "B_renshou", "rule": config.RULE_SIMILARITY,
         "level": "WEAK", "reason": None, "risk": (), "reason_detail": "并列组相似度0.476190",
         "assignable": True, "fallback": False},
        {"a_pos": 1, "a_row": 3, "status": "REVIEW", "bi": None, "rule": None,
         "level": None, "reason": "U03", "risk": (), "reason_detail": "B_MULTI_USED;REJECTED=B_renshou",
         "assignable": False, "fallback": False},
    ])
    out, added = main._reassign_released_by_similarity(final, A_std, B_std)
    assert added == 0
    assert out.at[0, "status"] == "MATCH" and out.at[0, "bi"] == "B_renshou"
    assert out.at[1, "status"] == "REVIEW" and pd.isna(out.at[1, "bi"])


def test_reassign_released_blocks_u03_stealing_free_b_from_higher_u02_capital_normal():
    """首都师大历史学场景：低分 U03(0.08) 不能抢走同组高分 U02(0.3243) 正在竞争的空闲 B。"""
    A_std = _std_frame([
        {"a_pos": 0, "major_base": "历史学", "prof_set": frozenset({"公费师范生"}),
         "similarity_text": "(乡村教师支持计划,大兴区1人,平谷区1人)(师范)(乡村教师)"},
        {"a_pos": 1, "major_base": "历史学", "prof_set": frozenset({"公费师范生"}),
         "similarity_text": "(师范)(地理科学师范双学士学位项目)"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_daxing", "major_base": "历史学", "prof_set": frozenset(),
         "similarity_text": "师范;乡村教师;大兴区"},
    ])
    final = pd.DataFrame([
        {"a_pos": 0, "a_row": 2, "status": "REVIEW", "bi": None, "rule": None, "level": None,
         "reason": "U02", "risk": (), "reason_detail": "TIED=B_daxing,B_pinggu",
         "assignable": False, "fallback": False},
        {"a_pos": 1, "a_row": 3, "status": "REVIEW", "bi": None, "rule": None, "level": None,
         "reason": "U03", "risk": (), "reason_detail": "B_MULTI_USED;REJECTED=B_shifan",
         "assignable": False, "fallback": False},
    ])
    out, added = main._reassign_released_by_similarity(final, A_std, B_std)
    assert added == 0
    assert out.at[1, "status"] == "REVIEW" and out.at[1, "bi"] is None


def test_reassign_released_blocks_same_partial_token_tie_lanzhou_case():
    """兰州城市学院场景：建档立卡专项与少数民族紧缺均只命中 藏区专项 的局部泛词 {专项}，双方均不配。"""
    A_std = _std_frame([
        {"a_pos": 0, "major_base": "网络与新媒体", "prof_set": frozenset({"建档立卡专项"}),
         "similarity_text": "(建档立卡专项)"},
        {"a_pos": 1, "major_base": "网络与新媒体", "prof_set": frozenset({"少数民族紧缺人才培养专项"}),
         "similarity_text": "(少数民族紧缺人才培养专项)(其他民族地区专项)"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_zangqu", "major_base": "网络与新媒体", "prof_set": frozenset(),
         "similarity_text": "藏区专项"},
    ])
    final = pd.DataFrame([
        {"a_pos": 0, "a_row": 2, "status": "REVIEW", "bi": None, "rule": None, "level": None,
         "reason": "U03", "risk": (), "reason_detail": "B_MULTI_USED", "assignable": False, "fallback": False},
        {"a_pos": 1, "a_row": 3, "status": "REVIEW", "bi": None, "rule": None, "level": None,
         "reason": "U03", "risk": (), "reason_detail": "B_MULTI_USED", "assignable": False, "fallback": False},
    ])
    out, added = main._reassign_released_by_similarity(final, A_std, B_std)
    assert added == 0
    assert list(out["status"]) == ["REVIEW", "REVIEW"]


def test_reassign_released_blocks_one_empty_evicting_both_empty_same_cov_qingdao():
    """青岛科大场景：双方均 100% 覆盖 B 文本时，预科班(one_empty) 不得凭短文本顶掉普通班(both_empty)。"""
    A_std = _std_frame([
        {"a_pos": 0, "major_base": "工商管理", "prof_set": frozenset(),
         "similarity_text": "(数智企业管理方向)(第一年在四方校区就读)"},
        {"a_pos": 1, "major_base": "工商管理", "prof_set": frozenset({"预科班", "单列类"}),
         "similarity_text": "(数智企业管理方向)(在本校预科一年)"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_dir", "major_base": "工商管理", "prof_set": frozenset(),
         "similarity_text": "数智企业管理方向"},
    ])
    final = pd.DataFrame([
        {"a_pos": 0, "a_row": 2, "status": "MATCH", "bi": "B_dir", "rule": "R201",
         "level": "STRONG", "reason": None, "risk": (), "reason_detail": "",
         "assignable": True, "fallback": False},
        {"a_pos": 1, "a_row": 3, "status": "REVIEW", "bi": None, "rule": None, "level": None,
         "reason": "U03", "risk": (), "reason_detail": "B_MULTI_USED", "assignable": False, "fallback": False},
    ])
    out, added = main._reassign_released_by_similarity(final, A_std, B_std)
    assert added == 0
    assert out.at[0, "status"] == "MATCH" and out.at[0, "bi"] == "B_dir"


def test_r704_blocks_short_generic_stealing_from_superset_match_lanzhou_tech():
    """兰州理工场景：国家专项仅命中 {专项}(sim=0.25) 不得抢走命中 {民族,专项}(sim=0.125) 的民族专项 B。"""
    A_std = _std_frame([
        {"a_pos": 0, "major_base": "知识产权", "prof_set": frozenset({"国家专项"}),
         "similarity_text": "(国家专项计划)"},
        {"a_pos": 1, "major_base": "知识产权", "prof_set": frozenset({"少数民族紧缺人才培养专项"}),
         "similarity_text": "(少数民族紧缺人才培养专项)(其他民族地区专项(不区分民族成分面向临夏州))"},
    ])
    B_std = _std_frame([
        {"b_pos": 0, "b_id": "B_minzu", "major_base": "知识产权", "prof_set": frozenset(),
         "similarity_text": "民族专项"},
    ])
    final = pd.DataFrame([
        {"a_pos": 0, "a_row": 2, "status": "REVIEW", "bi": None, "rule": None, "level": None,
         "reason": "U02", "risk": (), "reason_detail": "", "assignable": False, "fallback": False},
        {"a_pos": 1, "a_row": 3, "status": "REVIEW", "bi": None, "rule": None, "level": None,
         "reason": "U03", "risk": (), "reason_detail": "", "assignable": False, "fallback": False},
    ])
    out, added = sf.run_fallback(A_std, B_std, final)
    assert added == 0
    assert list(out["status"]) == ["REVIEW", "REVIEW"]


# ============================================================
# 5. 2026-12-10 风险审计加固回归
# ============================================================


def test_loader_calamine_oom_refuses_openpyxl_when_file_too_large(tmp_path, monkeypatch):
    """大文件超过 _OPENPYXL_FALLBACK_MAX_MB 时，calamine OOM 必须快速失败，不得回退 openpyxl。"""
    xlsx = tmp_path / "huge.xlsx"
    pd.DataFrame({"院校": ["测试大学"], "专业": ["法学"]}).to_excel(xlsx, index=False)

    calls = []

    def fake_read_excel(_path, **kwargs):
        calls.append(kwargs.get("engine"))
        raise RuntimeError("memory allocation of 2147483648 bytes failed")

    monkeypatch.setattr(loader.pd, "read_excel", fake_read_excel)
    monkeypatch.setattr(loader, "_OPENPYXL_FALLBACK_MAX_MB", 0)
    with pytest.raises(InputError) as ei:
        loader.read_table(xlsx, 0)
    assert calls == ["calamine"]
    assert "拒绝自动回退 openpyxl" in str(ei.value)
    assert "另存为 CSV" in str(ei.value)


def test_check_columns_b_missing_collect_prints_notice_without_mutating_missing(capsys):
    """B 表缺少可选列 是否征集 时打印一次提示，且不污染 check_columns 的 missing 返回值。"""
    df = make_b_table([{}])
    assert config.B_COLLECT_COLUMN not in df.columns
    missing = loader.check_columns(df, config.B_COLUMNS, "B")
    out = capsys.readouterr().out
    assert missing == []
    assert f"B 表缺少可选列：{config.B_COLLECT_COLUMN}" in out


def test_global_check_lazy_expands_fallback_layers():
    """global_check 按层惰性展开：首选层胜出时不计算次优层相似度，单候选 sim<=0 仍生效。"""
    a = {**BASE, "layer": "本科", "subject": "物理类", "major_code": "01"}
    b_top = {"b_id": "B_top", "layer": "本科", "subject": "物理类", "major_code": "01"}
    b_fb = {"b_id": "B_fb", "layer": None, "subject": "物理类", "major_code": "02"}
    r = _res(a, [b_top, b_fb], 0, 2)
    assert len(r.priority) == 2

    # 1) 首选层胜出：不得调用次优层 B_fb 的 sim_fn
    called = []

    def sim_ok(a_pos, bid):
        called.append((a_pos, bid))
        return 0.5

    out, _ = global_check.allocate([r], None, sim_fn=sim_ok)
    assert (out[0].status, out[0].bi) == ("MATCH", "B_top")
    assert called == [(0, "B_top")]

    # 2) 首选层单候选 sim <= 0：仍按 12-02 规则拒掉并推进到次优层 B_fb
    called2 = []

    def sim_reject_top(a_pos, bid):
        called2.append((a_pos, bid))
        return 0.0 if bid == "B_top" else 0.5

    out2, _ = global_check.allocate([r], None, sim_fn=sim_reject_top)
    assert (out2[0].status, out2[0].bi, out2[0].fallback) == ("MATCH", "B_fb", True)
    assert called2 == [(0, "B_top"), (0, "B_fb")]


def test_similarity_fallback_cache_cap_and_missing_apos_column():
    """验证相似度 lru_cache 上限为 16384，且 final 缺少 a_pos 列时不报 KeyError。"""
    assert sf._norm_segments.cache_info().maxsize == 16384
    assert sf._tokens_tuple.cache_info().maxsize == 16384

    A_std = pd.DataFrame([
        {"a_pos": 0, "school_id": "1", "province": "北京", "major_base": "电气工程", "collect": False,
         "subject": "综合", "prof_set": frozenset(), "similarity_text": "智能电网"},
        {"a_pos": 1, "school_id": "1", "province": "北京", "major_base": "电气工程", "collect": False,
         "subject": "综合", "prof_set": frozenset(), "similarity_text": "主校区"},
    ])
    B_std = pd.DataFrame([
        {"b_pos": 0, "b_id": "B_smart", "school_id": "1", "province": "北京", "major_base": "电气工程", "collect": False,
         "subject": "综合", "prof_set": frozenset(), "similarity_text": "智能电网"},
        {"b_pos": 1, "b_id": "B_plain", "school_id": "1", "province": "北京", "major_base": "电气工程", "collect": False,
         "subject": "综合", "prof_set": frozenset(), "similarity_text": ""},
    ])
    final_no_apos = pd.DataFrame([
        {"a_row": 2, "status": "MATCH", "bi": "B_smart", "rule": config.RULE_SIMILARITY,
         "level": "WEAK", "reason": None, "risk": (), "reason_detail": "并列组相似度1.000000",
         "assignable": True, "fallback": False},
        {"a_row": 3, "status": "REVIEW", "bi": None, "rule": None,
         "level": None, "reason": "U02", "risk": (), "reason_detail": "TIED=B_plain,B_smart",
         "assignable": False, "fallback": False},
    ])
    out, n = sf.run_fallback(A_std, B_std, final_no_apos, guard=lambda *_args: True)
    assert n == 1 and out.at[1, "bi"] == "B_plain"


