# -*- coding: utf-8 -*-
"""边防军人子女预科班：按专业标签 + 原专业名称含“预科”映射内部匹配键回归测试。"""
from pathlib import Path

import pandas as pd
import pytest

import config
import hard_rules as hr
import main as app
import selftest_new_schema
from errors import ConfigError
from tests import factories as f


@pytest.mark.parametrize("major_base,tags,expected", [
    ("预科班", frozenset({"边防军人子女预科班"}), "边防军人子女预科班"),
    ("本科预科班", frozenset({"边防军人子女预科班"}), "边防军人子女预科班"),
    ("本科预科班", frozenset({"边防军人子女预科班", "一段"}), "边防军人子女预科班"),
    ("边防军人子女预科", frozenset({"边防军人子女预科班"}), "边防军人子女预科班"),
    ("边防军人子女预科班", frozenset({"边防军人子女预科班"}), "边防军人子女预科班"),
    # 不含“预科”的具体专业名：绝不映射
    ("土木工程", frozenset({"边防军人子女预科班"}), "土木工程"),
    ("法学", frozenset({"边防军人子女预科班"}), "法学"),
    # 标签为空（不做无标签兜底）：绝不映射
    ("边防军人子女预科", frozenset(), "边防军人子女预科"),
    ("预科班", frozenset(), "预科班"),
    # 其它预科标签（预科班 / 少数民族预科班）：绝不映射
    ("民族预科班", frozenset({"预科班"}), "民族预科班"),
    ("本科预科班", frozenset({"少数民族预科班"}), "本科预科班"),
    ("少数民族预科", frozenset({"少数民族预科班"}), "少数民族预科"),
    # 空值安全返回
    (None, frozenset({"边防军人子女预科班"}), None),
])
def test_map_major_base_by_prof_rules(major_base, tags, expected):
    assert hr.map_major_base_by_prof(major_base, tags) == expected


def test_prof_tag_major_base_map_config_validation(monkeypatch):
    monkeypatch.setattr(config, "PROF_TAG_MAJOR_BASE_MAP", "bad")
    with pytest.raises(ConfigError):
        config.validate_config()

    monkeypatch.setattr(config, "PROF_TAG_MAJOR_BASE_MAP", (("边防军人子女预科班", ""),))
    with pytest.raises(ConfigError):
        config.validate_config()

    monkeypatch.setattr(config, "PROF_TAG_MAJOR_BASE_MAP", (("边防军人子女预科班", "", "边防军人子女预科班"),))
    with pytest.raises(ConfigError):
        config.validate_config()


def test_end_to_end_bianfang_yuke_matches_and_preserves_raw_major_names(tmp_path, monkeypatch):
    d = Path(tmp_path)
    d.mkdir(parents=True, exist_ok=True)

    a = f.make_a_table([
        # 1. 河北/山东样式：A 叫“本科预科班”，标签含“边防军人子女预科班” -> 应配上 B“边防军人子女预科班”
        {"school_id": "太原学院", "province": "130000", "major_name": "本科预科班", "subject": "物理"},
        # 2. 四川样式：A 叫“边防军人子女预科”，标签“边防军人子女预科班” -> 应配上 B“边防军人子女预科班”
        {"school_id": "太原学院", "province": "130000", "major_name": "边防军人子女预科", "subject": "历史"},
        # 3. 其它预科标签（民族预科班 + 标签=预科班） -> 不映射，与 B“预科班”保持 U01
        {"school_id": "太原学院", "province": "130000", "major_name": "民族预科班", "subject": "物理"},
        # 4. 具体专业即使带“边防军人子女预科班”标签 -> 不含“预科”，绝不映射去抢预科 B
        {"school_id": "太原学院", "province": "130000", "major_name": "土木工程", "subject": "物理"},
    ])
    a["批次类型"] = ["普通类", "普通类", "普通类", "普通类"]
    a["专业标签"] = ["边防军人子女预科班;一段", "边防军人子女预科班", "预科班", "边防军人子女预科班"]
    a["专业层次"] = ["本科", "本科", "本科", "本科"]
    a["编号"] = [101, 102, 103, 104]

    b = f.make_b_table([
        {"major_name": "边防军人子女预科班", "batch": "普通类", "subject": "物理"},
        {"major_name": "边防军人子女预科班", "batch": "普通类", "subject": "历史"},
        {"major_name": "预科班", "batch": "普通类", "subject": "物理"},
    ])
    b["院校"] = ["太原学院", "太原学院", "太原学院"]
    b["省份"] = ["河北", "河北", "河北"]
    b["标签"] = ["边防军人子女预科班", "边防军人子女预科班", "预科班"]

    in_a, in_b, out_p = d / "A.xlsx", d / "B.xlsx", d / "out.xlsx"
    a.to_excel(in_a, index=False)
    b.to_excel(in_b, index=False)

    batch = f.write_a_batch_csv(d, f.make_a_batch_df([("130000", 2026, "本科批", "1")]))
    prov = f.write_province_batch_xlsx(d, f.make_province_batch_df([("130000", "本科批")]))
    for k, v in (
        ("A_BATCH_TABLE", batch),
        ("PROVINCE_BATCH_LIST", prov),
        ("OUTPUT", out_p),
        ("KEYWORD_REPORT", d / "kw.csv"),
        ("PREVIEW_OUTPUT_DIR", d / "pv"),
        ("TESTTMP_DIR", d / "tmp"),
        ("BASELINE_DIR", d / "base"),
    ):
        monkeypatch.setattr(config, k, v)

    app.main(["--input-a", str(in_a), "--input-b", str(in_b), "--output", str(out_p)])

    # 严格输出契约自测必须通过（验证原始专业名称一字未改）
    assert selftest_new_schema.main(["--input-a", str(in_a), "--input-b", str(in_b), "--output", str(out_p)]) == 0

    sheets = pd.read_excel(out_p, sheet_name=None, dtype=object, keep_default_na=False, na_values=[])
    sa, sb, sm = sheets["ASHEET"], sheets["BSHEET"], sheets["匹配表"]

    # 前两条边防预科成功匹配，且 ASHEET / 匹配表 / BSHEET 原始专业名称完全保留原样
    assert list(sa["match_status"]) == ["MATCH", "MATCH", "UNMATCH", "UNMATCH"]
    assert list(sa["reason"]) == ["", "", "U01", "U01"]
    assert list(sa["专业名称"]) == ["本科预科班", "边防军人子女预科", "民族预科班", "土木工程"]
    assert list(sm["专业名称"]) == ["本科预科班", "边防军人子女预科"]
    assert list(sb["专业名称"]) == ["边防军人子女预科班", "边防军人子女预科班", "预科班"]
