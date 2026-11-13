# -*- coding: utf-8 -*-
"""t24：匹配表新增 8 列、输出隔离、MATCH reason 清空。"""
from pathlib import Path

import pandas as pd
import pytest

import config
import loader
import main as app
import selftest_new_schema as st
from tests import factories as f


def _setup(tmp_path, monkeypatch, out_name="out.xlsx"):
    d = Path(tmp_path); d.mkdir(parents=True, exist_ok=True)
    return d


def _run(d, monkeypatch, a, b, out_name="out.xlsx"):
    d = Path(d); d.mkdir(parents=True, exist_ok=True)
    a.to_excel(d / "A.xlsx", index=False)
    b.to_excel(d / "B.xlsx", index=False)
    batch = f.write_a_batch_csv(d, f.make_a_batch_df([("130000", 2026, "本科批", "1")]))
    prov = f.write_province_batch_xlsx(d, f.make_province_batch_df([("130000", "本科批")]))
    for k, v in (("A_BATCH_TABLE", batch), ("PROVINCE_BATCH_LIST", prov),
                 ("OUTPUT", d / "default" / "匹配结果.xlsx"),
                 ("KEYWORD_REPORT", d / "default" / "kw.csv"),
                 ("PREVIEW_OUTPUT_DIR", d / "default" / "pv"),
                 ("TESTTMP_DIR", d / "default" / "tmp"),
                 ("BASELINE_DIR", d / "default" / "base")):
        monkeypatch.setattr(config, k, v)
    out = d / out_name
    app.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
              "--output", str(out)])
    return out


def _small_tables():
    a = f.make_a_table([
        {"school_id": "测试大学", "province": "130000", "major_name": "专业一"},
        {"school_id": "测试大学", "province": "130000", "major_name": "专业一"},
        {"school_id": "测试大学", "province": "130000", "major_name": "无候选专业"},
    ])
    a["批次类型"] = "普通类"; a["专业标签"] = ["师范", "中外合作", ""]
    a["专业性质"] = ["旧A", "", "旧C"]      # 只展示
    a["专业层次"] = "本科"; a["编号"] = [7, 7, 8]
    b = f.make_b_table([
        {"major_name": "专业一", "major_code": "0001", "batch": "本科批"},
        {"major_name": "专业一", "major_code": "0002", "batch": "本科批"},
    ])
    b["院校"] = "测试大学"; b["省份"] = "河北"; b["标签"] = ["师范", ""]
    b["入库ID"] = ["000123", "LONG-ID-XYZ"]
    b["轮次编号"] = [1, None]
    b["任务编号"] = ["T-001", None]
    b["单元编号"] = [123, None]
    return a, b


def test_match_sheet_metadata_columns(tmp_path, monkeypatch):
    d = _setup(tmp_path, monkeypatch)
    a, b = _small_tables()
    out = _run(d, monkeypatch, a, b)
    sheets = pd.read_excel(out, sheet_name=None, dtype=object,
                           keep_default_na=False, na_values=[])
    sa, sb, sm = sheets["ASHEET"], sheets["BSHEET"], sheets["匹配表"]
    _targets = [t for t, _s in config.MATCH_SCORE_TARGETS if t not in a.columns]
    expected = (list(a.columns) + _targets + list(config.B_OUTPUT_META_COLUMNS)
                + list(config.MATCH_JUDGMENT_COLUMNS))
    assert list(sm.columns) == expected
    match_rows = [i for i in range(len(sa)) if str(sa.at[i, "match_status"]) == "MATCH"]
    assert len(sm) == len(match_rows) == 2

    # A 判定四列与 ASHEET 的 MATCH 子集按原顺序对应
    for j, i in enumerate(match_rows):
        for c in config.MATCH_JUDGMENT_COLUMNS:
            assert str(sa.at[i, c]) == str(sm.at[j, c])
    # B 四列只跟随最终 B
    bs = sb.set_index("B_ID")
    for j, i in enumerate(match_rows):
        bid = sa.at[i, "B_ID"]
        for c in config.B_OUTPUT_META_COLUMNS:
            assert str(sm.at[j, c]) == str(bs.at[bid, c]), (i, c)
    # 编号重复仍按 MATCH 原顺序，UNMATCH 不进入匹配表
    assert list(sm["编号"]) == [7, 7]
    # 前导零/长文本 ID 类型保真
    ids = [str(sm.at[j, "入库ID"]) for j in range(len(sm))]
    assert "000123" in ids and "LONG-ID-XYZ" in ids
    # 三新分数列已撤销
    for c in [x for x, _s in config.MATCH_NEW_COLUMNS]:
        assert c not in sm.columns
    # MATCH reason 必须为空（R701/R702 也清空，detail 保留）
    for i in range(len(sa)):
        if str(sa.at[i, "match_status"]) == "MATCH":
            assert str(sa.at[i, "reason"]) == ""
    assert st.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
                    "--output", str(out)]) == 0


def test_a_column_collides_with_b_meta_fails(tmp_path, monkeypatch):
    d = _setup(tmp_path, monkeypatch)
    a, b = _small_tables()
    a["入库ID"] = "X"
    a.to_excel(d / "A.xlsx", index=False)
    b.to_excel(d / "B.xlsx", index=False)
    batch = f.write_a_batch_csv(d, f.make_a_batch_df([("130000", 2026, "本科批", "1")]))
    prov = f.write_province_batch_xlsx(d, f.make_province_batch_df([("130000", "本科批")]))
    monkeypatch.setattr(config, "A_BATCH_TABLE", batch)
    monkeypatch.setattr(config, "PROVINCE_BATCH_LIST", prov)
    with pytest.raises(loader.FatalDataError) as err:
        app.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
                  "--output", str(d / "bad.xlsx")])
    assert "入库ID" in str(err.value)


def test_match_sheet_missing_b_meta_warns(tmp_path, monkeypatch, capsys):
    d = _setup(tmp_path, monkeypatch)
    a, b = _small_tables()
    b = b.drop(columns=["入库ID"])
    out = _run(d, monkeypatch, a, b)
    text = capsys.readouterr().out
    assert text.count("缺少输出元数据列：入库ID") == 1
    sm = pd.read_excel(out, sheet_name="匹配表", dtype=object,
                       keep_default_na=False, na_values=[])
    assert list(sm["入库ID"].astype(str)) == ["", ""]


def test_output_isolated_and_not_input(tmp_path, monkeypatch):
    d = _setup(tmp_path, monkeypatch)
    a, b = _small_tables()
    out = _run(d, monkeypatch, a, b)
    default_dir = d / "default"
    assert not default_dir.exists(), "显式 --output 不应在 config.OUTPUT 目录留副报告"
    assert (d / "硬规则取值对照.csv").is_file()
    assert (d / "硬规则淘汰统计.csv").is_file()
    # 输出等于输入必须早期拒绝
    a.to_excel(d / "A2.xlsx", index=False)
    a.to_excel(d / "B2.xlsx", index=False)
    with pytest.raises(loader.FatalDataError):
        app.main(["--input-a", str(d / "A2.xlsx"), "--input-b", str(d / "B2.xlsx"),
                  "--output", str(d / "A2.xlsx")])


def test_match_reason_cleared_for_remediation():
    final = pd.DataFrame({
        "status": ["MATCH", "MATCH", "UNMATCH"],
        "reason": ["U02", "U02", "U01"],
        "reason_detail": ["二次匹配", "末位一对一", "无候选"],
        "rule": ["R701", "R702", None],
    })
    out = app._clear_match_reason(final)
    assert list(out["reason"]) == [None, None, "U01"]
    assert list(out["reason_detail"]) == ["二次匹配", "末位一对一", "无候选"]
    assert list(out["rule"])[:2] == ["R701", "R702"] and pd.isna(out["rule"].iloc[2])
