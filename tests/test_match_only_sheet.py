# -*- coding: utf-8 -*-
"""t31：匹配表只含 MATCH 行；ASHEET/BSHEET 仍全量。"""
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

ABC = Path(__file__).resolve().parents[1]
D_REF = Path(r"D:\匹配结果字段表.xlsx")

import config
import main as app
import selftest_new_schema as st
from tests import factories as f


def _reference_headers():
    if not D_REF.is_file():
        pytest.skip("D:/匹配结果字段表.xlsx 不可读")
    wb = load_workbook(D_REF, read_only=True, data_only=True)
    try:
        return list(next(wb[wb.sheetnames[0]].iter_rows(values_only=True)))
    finally:
        wb.close()


def _run(tmp_path, monkeypatch, a, b, name="out.xlsx"):
    d = Path(tmp_path); d.mkdir(parents=True, exist_ok=True)
    a.to_excel(d / "A.xlsx", index=False); b.to_excel(d / "B.xlsx", index=False)
    batch = f.write_a_batch_csv(d, f.make_a_batch_df([("130000", 2026, "本科批", "1")]))
    prov = f.write_province_batch_xlsx(d, f.make_province_batch_df([("130000", "本科批")]))
    for k, v in (("A_BATCH_TABLE", batch), ("PROVINCE_BATCH_LIST", prov),
                 ("OUTPUT", d / "default" / "x.xlsx"), ("KEYWORD_REPORT", d / "default" / "k.csv"),
                 ("PREVIEW_OUTPUT_DIR", d / "default" / "p"), ("TESTTMP_DIR", d / "default" / "t"),
                 ("BASELINE_DIR", d / "default" / "b")):
        monkeypatch.setattr(config, k, v)
    out = d / name
    app.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
              "--output", str(out)])
    return d, out


def _a_with_70_columns(rows, headers):
    a = f.make_a_table(rows)
    for h in headers:
        if h not in a.columns:
            a[h] = None
    return a.reindex(columns=headers)


def _mixed():
    a = _a_with_70_columns([
        {"school_id": "测试大学", "province": "130000", "major_name": "专业一"},
        {"school_id": "测试大学", "province": "130000", "major_name": "专业二"},
        {"school_id": "测试大学", "province": "130000", "major_name": "专业三"},
        {"school_id": "测试大学", "province": "130000", "major_name": "无候选专业"},
    ], _reference_headers()[:70])
    a["批次类型"] = "普通类"; a["专业标签"] = "师范"; a["专业层次"] = "本科"
    a["编号"] = [1, 2, 3, 4]
    b = f.make_b_table([
        {"major_name": "专业一", "major_code": "0001", "batch": "本科批"},
        {"major_name": "专业二", "major_code": "0002", "batch": "本科批"},
        {"major_name": "专业三", "major_code": "0003", "batch": "本科批"},
        {"major_name": "专业三", "major_code": "0003", "batch": "本科批"},
    ])
    b["院校"] = "测试大学"; b["省份"] = "河北"; b["标签"] = "师范"
    return a, b


def test_mixed_status_match_sheet_only_match_rows(tmp_path, monkeypatch):
    headers = _reference_headers()
    a, b = _mixed()
    d, out = _run(tmp_path, monkeypatch, a, b)
    sheets = pd.read_excel(out, sheet_name=None, dtype=object,
                           keep_default_na=False, na_values=[])
    sa, sb, sm = sheets["ASHEET"], sheets["BSHEET"], sheets["匹配表"]
    assert list(sm.columns) == headers
    assert len(sa) == 4 and len(sb) == 4
    status = sa["match_status"].tolist()
    assert status.count("MATCH") == 2
    assert status.count("REVIEW") == 1
    assert status.count("UNMATCH") == 1
    assert len(sm) == 2
    # 匹配表行严格对应 ASHEET 的 MATCH 子集（按 A_scope 原顺序）
    match_rows = [i for i, s in enumerate(status) if s == "MATCH"]
    assert [sm.at[j, "编号"] for j in range(len(sm))] == [sa.at[i, "编号"] for i in match_rows]
    for j, i in enumerate(match_rows):
        assert str(sm.at[j, "match_status"]) == "MATCH"
        assert str(sa.at[i, "B_ID"]) != ""
    # 被过滤的两行确实不在匹配表
    omitted = [sa.at[i, "编号"] for i in range(len(sa)) if status[i] != "MATCH"]
    assert all(x not in list(sm["编号"]) for x in omitted)
    assert st.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
                    "--output", str(out)]) == 0


def test_zero_match_sheet_header_only_and_selftest_ok(tmp_path, monkeypatch, capsys):
    headers = _reference_headers()
    a = _a_with_70_columns([
        {"school_id": "测试大学", "province": "130000", "major_name": "无候选专业"},
    ], headers[:70])
    a["批次类型"] = "普通类"; a["专业标签"] = "师范"; a["专业层次"] = "本科"; a["编号"] = [1]
    b = f.make_b_table([{"major_name": "专业一", "major_code": "0001", "batch": "本科批"}])
    b["院校"] = "测试大学"; b["省份"] = "河北"; b["标签"] = "师范"
    d, out = _run(tmp_path, monkeypatch, a, b)
    sheets = pd.read_excel(out, sheet_name=None, dtype=object,
                           keep_default_na=False, na_values=[])
    assert len(sheets["ASHEET"]) == 1
    assert sheets["ASHEET"].iloc[0]["match_status"] == "UNMATCH"
    assert len(sheets["BSHEET"]) == 1
    assert len(sheets["匹配表"]) == 0
    assert list(sheets["匹配表"].columns) == headers
    text = capsys.readouterr().out
    assert "匹配表仅写 MATCH 行：0 条" in text
    assert "行数为 0，仅写出表头" in text
    assert st.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
                    "--output", str(out)]) == 0
