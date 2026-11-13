# -*- coding: utf-8 -*-
"""t25/t26：匹配表 12 目标列赋值；非 MATCH 保留 A 原值。"""
from pathlib import Path

import pandas as pd
import pytest

import config
import main as app
import selftest_new_schema as st
from tests import factories as f

TARGETS = [t for t, _s in config.MATCH_SCORE_TARGETS]
A_VALUES = {t: 1000 + i for i, t in enumerate(TARGETS)}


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
    return out


def _a(major="专业一", label="师范", num=7):
    a = f.make_a_table([{"school_id": "测试大学", "province": "130000", "major_name": major}])
    a["批次类型"] = "普通类"; a["专业标签"] = label; a["专业层次"] = "本科"; a["编号"] = num
    for t, v in A_VALUES.items():
        a[t] = v
    a["最近二年最低分"] = 222
    return a


def _b(major="专业一", label="师范", **scores):
    b = f.make_b_table([{"major_name": major, "batch": "本科批"}])
    b["院校"] = "测试大学"; b["省份"] = "河北"; b["标签"] = label
    for src in ("录取人数", "最低分", "最低分位次", "最高分", "最高分位次", "平均分", "平均分位次"):
        b[src] = scores.get(src, None)
    return b


def _read(out):
    return pd.read_excel(out, sheet_name=None, dtype=object,
                         keep_default_na=False, na_values=[])


def test_full_b_overwrites_base_and_recent(tmp_path, monkeypatch):
    b = _b(录取人数=10, 最低分=500, 最低分位次=1000, 最高分=0,
           最高分位次=50, 平均分=550, 平均分位次=750)
    sheets = _read(_run(tmp_path, monkeypatch, _a(), b))
    sm = sheets["匹配表"].iloc[0]
    assert float(sm["录取人数"]) == 10 and float(sm["最近一年录取人数"]) == 10
    assert float(sm["最低分"]) == 500 and float(sm["最近一年最低分"]) == 500
    assert float(sm["最低位次"]) == 1000 and float(sm["最近一年最低位次"]) == 1000
    assert float(sm["最高分"]) == 0 and float(sm["最近一年最高分"]) == 0
    assert float(sm["最高位次"]) == 50 and float(sm["最近一年最高位次"]) == 50
    assert float(sm["平均分"]) == 550 and float(sm["平均位次"]) == 750
    # ASHEET 原值不动
    assert float(sheets["ASHEET"].iloc[0]["最低分"]) == A_VALUES["最低分"]
    d = Path(tmp_path)
    assert st.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
                    "--output", str(d / "out.xlsx")]) == 0


def test_partial_b_keeps_each_a_value(tmp_path, monkeypatch):
    # 仅最低分有值；其余 B 空 -> 对应目标各自保留 A 原值（基础/最近一年可不同）
    b = _b(最低分=480)
    sheets = _read(_run(tmp_path, monkeypatch, _a(), b))
    sm = sheets["匹配表"].iloc[0]
    assert float(sm["最低分"]) == 480 and float(sm["最近一年最低分"]) == 480
    for t in ("录取人数", "最近一年录取人数", "最高分", "最近一年最高分",
              "平均分", "平均位次", "最低位次", "最近一年最低位次"):
        assert float(sm[t]) == A_VALUES[t], t
    assert float(sheets["ASHEET"].iloc[0]["最近一年最低分"]) == A_VALUES["最近一年最低分"]


def test_nonmatch_keeps_targets_in_asheet_but_match_sheet_empty(tmp_path, monkeypatch):
    a = _a(major="无候选专业")
    b = _b(major="专业一")  # 有 B 行保持 A 在范围内，但不同专业不匹配
    sheets = _read(_run(tmp_path, monkeypatch, a, b))
    sa = sheets["ASHEET"].iloc[0]
    assert str(sa["match_status"]) == "UNMATCH"
    assert len(sheets["匹配表"]) == 0
    for t in TARGETS:
        assert float(sa[t]) == A_VALUES[t], t
    assert float(sa["最近二年最低分"]) == 222
    assert float(sa["最低分"]) == A_VALUES["最低分"]

def test_spaced_target_header_updates_in_place(tmp_path, monkeypatch):
    a = _a()
    a = a.rename(columns={"最低分": " 最低分 "})
    b = _b(最低分="580.5")
    out = _run(tmp_path, monkeypatch, a, b)
    sheets = _read(out)
    sm = sheets["匹配表"]
    assert "最低分" not in sm.columns
    assert " 最低分 " in sm.columns
    assert float(sm.iloc[0][" 最低分 "]) == 580.5
    assert float(sm.iloc[0]["最近一年最低分"]) == 580.5
    d = Path(tmp_path)
    assert st.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
                    "--output", str(d / "out.xlsx")]) == 0


def test_missing_target_with_empty_b_is_blank_and_selftest_ok(tmp_path, monkeypatch):
    a = _a().drop(columns=["录取人数"])
    b = _b(最低分=480)  # 录取人数源为空
    out = _run(tmp_path, monkeypatch, a, b)
    sm = _read(out)["匹配表"]
    assert "录取人数" in sm.columns
    assert str(sm.iloc[0]["录取人数"]) == ""
    d = Path(tmp_path)
    assert st.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
                    "--output", str(d / "out.xlsx")]) == 0

def test_selftest_rejects_score_tampering(tmp_path, monkeypatch):
    a = _a()
    b = _b(最低分=500)
    out = _run(tmp_path, monkeypatch, a, b)
    sheets = _read(out)
    sheet = sheets["匹配表"]
    sheet.loc[0, "最低分"] = "500.0"  # 数字文本偷换
    bad = Path(tmp_path) / "bad.xlsx"
    with pd.ExcelWriter(bad) as w:
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name, index=False)
    with pytest.raises(SystemExit):
        st.main(["--input-a", str(Path(tmp_path) / "A.xlsx"),
                 "--input-b", str(Path(tmp_path) / "B.xlsx"), "--output", str(bad)])

    # 非 MATCH 的 ASHEET 原值被清 -> 非零（匹配表此时无该行）
    a2 = _a(major="无候选专业")
    b2 = _b(major="专业一")
    out2 = _run(tmp_path / "n", monkeypatch, a2, b2, "out2.xlsx")
    sheets2 = _read(out2)
    assert len(sheets2["匹配表"]) == 0
    sheets2["ASHEET"].loc[0, "最低分"] = ""
    bad2 = Path(tmp_path) / "n" / "bad2.xlsx"
    with pd.ExcelWriter(bad2) as w:
        for name, df in sheets2.items():
            df.to_excel(w, sheet_name=name, index=False)
    with pytest.raises(SystemExit):
        st.main(["--input-a", str(Path(tmp_path) / "n" / "A.xlsx"),
                 "--input-b", str(Path(tmp_path) / "n" / "B.xlsx"), "--output", str(bad2)])
