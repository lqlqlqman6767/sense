# -*- coding: utf-8 -*-
import pandas as pd
import pytest

import plan_tags
from errors import ConfigError


def _write_dict(path, rows):
    pd.DataFrame(rows, columns=["省份", "细分标签", "提取字段", "备注"]).to_excel(path, index=False)
    return path


def test_split_alias_parts():
    assert plan_tags.split_alias_parts("美国+联合培养") == ("美国", "联合培养")
    assert plan_tags.split_alias_parts("高职3+2") == ("高职3+2",)
    assert plan_tags.split_alias_parts("应用型本科+3+2") == ("应用型本科", "3+2")


def test_load_and_compute_basic(tmp_path):
    p = _write_dict(tmp_path / "p.xlsx", [
        ("河北", "国家专项", "国家专项计划/国家专项", ""),
        ("河北", "地方专项", "地方专项", ""),
    ])
    d = plan_tags.load_plan_tag_dict(p)
    df = pd.DataFrame({"专业名称": ["计算机", "法学"], "专业备注": ["国家专项", "普通"]})
    r = d.compute(df, pd.Series(["河北", "河北"]), ("major_name", "remark_major"), "A")
    assert len(d.tag_names) == 2
    assert r.mask[0] != 0
    assert r.text[0] == "国家专项"
    assert r.mask[1] == 0


def test_same_alias_two_tags_both_bits(tmp_path):
    p = _write_dict(tmp_path / "p.xlsx", [
        ("上海", "地方专项", "地方农村专项/地方专项", ""),
        ("上海", "地方农村专项", "", ""),
    ])
    d = plan_tags.load_plan_tag_dict(p)
    df = pd.DataFrame({"专业名称": ["法学"], "专业备注": ["地方农村专项"]})
    r = d.compute(df, pd.Series(["上海"]), ("major_name", "remark_major"), "A")
    assert bin(int(r.mask[0])).count("1") == 2


def test_duplicate_alias_same_tag_dedup(tmp_path):
    p = _write_dict(tmp_path / "p.xlsx", [("河北", "国家专项", "国家专项/国家专项", "")])
    d = plan_tags.load_plan_tag_dict(p)
    assert len(d.alias_table) == 1


def test_missing_column_raises(tmp_path):
    p = tmp_path / "bad.xlsx"
    pd.DataFrame({"省份": ["河北"], "细分标签": ["国家专项"]}).to_excel(p, index=False)
    with pytest.raises(ConfigError):
        plan_tags.load_plan_tag_dict(p)


def test_unknown_province(tmp_path):
    p = _write_dict(tmp_path / "p.xlsx", [("河北", "国家专项", "国家专项", "")])
    d = plan_tags.load_plan_tag_dict(p)
    df = pd.DataFrame({"专业名称": ["法学"], "专业备注": ["国家专项"]})
    r = d.compute(df, pd.Series(["西藏"]), ("major_name", "remark_major"), "A")
    assert r.unknown_provinces == ("西藏",)
    assert int(r.mask[0]) == 0
