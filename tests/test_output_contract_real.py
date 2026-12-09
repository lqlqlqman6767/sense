# -*- coding: utf-8 -*-
"""t19 O01–O03 真实合成 xlsx 端到端：R705 输出、原始列保真、严格 selftest。"""
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import config
import main as app
import selftest_new_schema as st
from tests import factories as f

VENV_PY = Path(r"C:\Users\kaopuai\PycharmProjects\WelcomeScreen\.venv\Scripts\python.exe")
BASE_OLD = "安徽科技学院"          # config.SCHOOL_NAME_MAP 命中 -> 安徽科技工程大学
BASE_NEW = "安徽科技工程大学"
UNKNOWN = "  不在映射的测试学校  "


def _tables():
    a = f.make_a_table([
        {"school_id": "范围外学校", "province": "130000", "major_name": "专业零"},
        {"school_id": BASE_OLD, "province": "130000", "major_name": "专业一",
         "special_code": "0001"},
        {"school_id": BASE_OLD, "province": "130000", "major_name": "专业二"},
        {"school_id": UNKNOWN, "province": "130000", "major_name": "专业三"},
    ])
    a["批次类型"] = "普通类"
    a["专业标签"] = ["", "师范", "中外合作", ""]
    a["编号"] = [1, 2, 3, 4]
    a["计划人数"] = [None, 5, None, None]
    a["自定义日期"] = [None, pd.Timestamp("2026-01-02"), None, None]
    a["自定义布尔"] = [None, True, None, None]
    a = a.rename(columns={"院校名称": " 院校名称 ", "专业标签": " 专业标签 "})

    b = f.make_b_table([
        {"major_name": "专业一", "major_code": "0001", "batch": "本科批", "最高分": 600,
         "最低分": 580, "最低分位次": 12345},
        {"major_name": "专业二", "major_code": "0002", "batch": "本科批"},
        {"major_name": "专业三", "major_code": "0003", "batch": "本科批"},
        {"major_name": "专业三", "major_code": "0004", "batch": "本科批",
         "数据颗粒度": "院校分"},
    ])
    b["院校"] = [BASE_OLD, BASE_OLD, UNKNOWN, UNKNOWN]
    b["标签"] = ["", "中外合作", "", ""]
    b = b.rename(columns={"院校": " 院校 ", "标签": " 标签 "})
    return a, b


def _run(tmp_path, monkeypatch, a, b, name="out.xlsx"):
    d = Path(tmp_path)
    a_path, b_path = d / "A.xlsx", d / "B.xlsx"
    a.to_excel(a_path, index=False)
    b.to_excel(b_path, index=False)
    batch = f.write_a_batch_csv(d, f.make_a_batch_df([("130000", 2026, "本科批", "1")]))
    prov = f.write_province_batch_xlsx(d, f.make_province_batch_df([("130000", "本科批")]))
    for k, v in (("A_BATCH_TABLE", batch), ("PROVINCE_BATCH_LIST", prov),
                 ("OUTPUT", d / name), ("KEYWORD_REPORT", d / "kw.csv"),
                 ("PREVIEW_OUTPUT_DIR", d / "pv"), ("TESTTMP_DIR", d / "tmp"),
                 ("BASELINE_DIR", d / "base")):
        monkeypatch.setattr(config, k, v)
    out = d / name
    app.main(["--input-a", str(a_path), "--input-b", str(b_path), "--output", str(out)])
    return a_path, b_path, out


def _read(path, sheet=None):
    return pd.read_excel(path, sheet_name=sheet, dtype=object,
                         keep_default_na=False, na_values=[])


def _blank(v):
    if v is None:
        return True
    try:
        if pd.isna(v):
            return True
    except (TypeError, ValueError):
        pass
    return str(v) == ""


def _same(src, got):
    if _blank(src) and _blank(got):
        return True
    if hasattr(src, "strftime") and hasattr(got, "strftime"):
        return pd.Timestamp(src) == pd.Timestamp(got)
    numeric = (int, float, np.integer, np.floating)
    if isinstance(src, numeric) and not isinstance(src, bool) and \
            isinstance(got, numeric) and not isinstance(got, bool):
        return float(src) == float(got)
    return type(src) is type(got) and str(src) == str(got)


def test_o01_o02_real_xlsx_roundtrip(tmp_path, monkeypatch):
    a, b = _tables()
    a_path, b_path, out = _run(tmp_path, monkeypatch, a, b)
    sheets = _read(out, None)
    assert list(sheets) == ["ASHEET", "BSHEET", "匹配表"]
    sa, sb, sm = sheets["ASHEET"], sheets["BSHEET"], sheets["匹配表"]

    assert list(sa.columns) == list(a.columns) + list(config.OUTPUT_REASON_COLUMNS)
    _targets = [t for t, _s in config.MATCH_SCORE_TARGETS if t not in a.columns]
    assert list(sm.columns) == (list(a.columns) + _targets + list(config.B_OUTPUT_META_COLUMNS)
        + list(config.MATCH_JUDGMENT_COLUMNS))
    assert list(sb.columns) == list(b.columns) + ["匹配状态", "关联e_id", "B_ID"]

    # A_scope = 源第 2..5 行（第 1 行范围外）；ASHEET/匹配表逐行对应
    assert len(sa) == 3 and len(sm) == 3
    a_school = " 院校名称 "
    for row, src_i in enumerate(range(1, len(a))):
        for col in a.columns:
            src, got = a.at[src_i, col], sa.at[row, col]
            if col == a_school:
                expected = BASE_NEW if src == BASE_OLD else (UNKNOWN if src == UNKNOWN else src)
                assert got == expected
            else:
                assert _same(src, got), f"ASHEET {col}: {src!r} != {got!r}"
            assert _same(src, sm.at[row, col]) or col == a_school

    # BSHEET 全量 4 行（含被过滤的“专业分”行），原列原值/类型
    assert len(sb) == len(b) == 4
    for i in range(len(b)):
        for col in b.columns:
            src, got = b.at[i, col], sb.at[i, col]
            if col == " 院校 ":
                expected = BASE_NEW if src == BASE_OLD else (UNKNOWN if src == UNKNOWN else src)
                assert got == expected
            else:
                assert _same(src, got), f"BSHEET {col}: {src!r} != {got!r}"
    assert str(sb.at[3, "匹配状态"]).startswith("未参与匹配")

    # R705：2026-12-09 起只允许“A 有标签、B 空”这个方向（B 有标签、A 空 -> 不配）
    sa = sa.set_index(pd.Index(range(len(sa))))
    r705 = sa[sa["match_rule"] == config.RULE_STAGE2]
    assert len(r705) == 1
    for _, row in r705.iterrows():
        assert config.RISK_PROF_EMPTY in str(row["risk"])
        assert config.RISK_PROF_EMPTY in str(row["reason_desc"])
        assert row["match_level_cn"] == "弱匹配" or "弱" in str(row["match_level_cn"])
    # 非 R705 的两条：一条标签一致、一条双方都空，都不应带“专业标签单侧为空”
    non_r705 = sa[(sa["match_rule"] != config.RULE_STAGE2) & (sa["match_status"] == "MATCH")]
    assert len(non_r705) == 2
    for _, row in non_r705.iterrows():
        assert config.RISK_PROF_EMPTY not in str(row["risk"])
        assert config.RISK_PROF_EMPTY not in str(row["reason_desc"])

    # 严格 selftest 对好输出 exit 0
    assert st.main(["--input-a", str(a_path), "--input-b", str(b_path),
                    "--output", str(out)]) == 0


def test_k03_bogus_unused_b(tmp_path, monkeypatch):
    d = Path(tmp_path) / "unused"
    d.mkdir(parents=True, exist_ok=True)
    a = f.make_a_table([{"school_id": "测试大学", "province": "130000", "major_name": "专业一"}])
    a["批次类型"] = "普通类"; a["专业标签"] = "师范"; a["专业层次"] = "本科"; a["编号"] = 1
    b = f.make_b_table([
        {"major_name": "专业一", "major_code": "0001", "batch": "本科批"},
        {"major_name": "专业一", "major_code": "0002", "batch": "本科批"},
    ])
    b["院校"] = "测试大学"; b["省份"] = "河北"; b["标签"] = ["师范", "中外合作"]
    _ap, _bp, out = _run(d, monkeypatch, a, b, "unused.xlsx")
    sheets = pd.read_excel(out, sheet_name=None, dtype=object,
                           keep_default_na=False, na_values=[])
    bs = sheets["BSHEET"]
    unused = bs.index[bs["匹配状态"] == "未匹配"]
    assert len(unused) == 1
    bs.loc[unused[0], "匹配状态"] = "BOGUS"
    bad = d / "bogus.xlsx"
    with pd.ExcelWriter(bad) as w:
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name, index=False)
    _expect_fail(_ap, _bp, bad)


def _variant(out, path, mutate):
    sheets = pd.read_excel(out, sheet_name=None, dtype=object,
                           keep_default_na=False, na_values=[])
    mutate(sheets)
    with pd.ExcelWriter(path) as w:
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name, index=False)
    return path


def _expect_fail(a_path, b_path, out):
    with pytest.raises(SystemExit) as e:
        st.main(["--input-a", str(a_path), "--input-b", str(b_path), "--output", str(out)])
    assert e.value.code != 0


def test_o03_selftest_detects_bad_outputs(tmp_path, monkeypatch):
    a, b = _tables()
    a_path, b_path, out = _run(tmp_path, monkeypatch, a, b)
    d = Path(tmp_path)

    def drop_b(s):
        s["BSHEET"] = s["BSHEET"].iloc[:-1].copy()

    def alter_a(s):
        s["ASHEET"].loc[0, "专业名称"] = "被改坏的专业"

    def bogus(s):
        s["ASHEET"].loc[0, "match_status"] = "BOGUS"

    def nonmatch_value(s):
        idx = s["ASHEET"].index[0]
        s["ASHEET"].loc[idx, "match_status"] = "UNMATCH"
        s["ASHEET"].loc[idx, "B_ID"] = ""
        s["匹配表"].loc[idx, "新最高"] = 999

    def r705_rule(s):
        idx = s["ASHEET"].index[s["ASHEET"]["match_rule"] == config.RULE_STAGE2][0]
        s["ASHEET"].loc[idx, "match_rule"] = "R101"

    def b_id_empty(s):
        s["BSHEET"].loc[0, "B_ID"] = ""

    def b_id_duplicate(s):
        s["BSHEET"].loc[1, "B_ID"] = s["BSHEET"].loc[0, "B_ID"]

    def b_id_shift(s):
        s["BSHEET"].loc[[0, 1], "B_ID"] = s["BSHEET"].loc[[1, 0], "B_ID"].to_numpy()

    def _matched_b_row(s):
        bid = s["ASHEET"].loc[s["ASHEET"]["match_status"] == "MATCH", "B_ID"].iloc[0]
        return s["BSHEET"].index[s["BSHEET"]["B_ID"] == bid][0]

    def e_id_wrong(s):
        s["BSHEET"].loc[_matched_b_row(s), "关联e_id"] = 999999

    def b_status_wrong(s):
        s["BSHEET"].loc[_matched_b_row(s), "匹配状态"] = "未匹配"

    def a_reason_empty(s):
        idx = s["ASHEET"].index[0]
        s["ASHEET"].loc[idx, "match_status"] = "UNMATCH"
        s["ASHEET"].loc[idx, "B_ID"] = ""
        s["ASHEET"].loc[idx, "reason"] = ""

    def hard_conflict_swap(s):
        # 把 MATCH 指向另一个标签不相容的 B，并同步 B 状态/e_id，验证 selftest 走共用硬规则
        ai = s["ASHEET"].index[s["ASHEET"]["match_status"] == "MATCH"][0]
        tag_col = next(c for c in s["BSHEET"].columns if str(c).strip() == "标签")
        target = s["BSHEET"].index[s["BSHEET"][tag_col] == "中外合作"][0]
        bid = s["BSHEET"].at[target, "B_ID"]
        s["ASHEET"].loc[ai, "B_ID"] = bid
        s["BSHEET"]["匹配状态"] = "未匹配"
        s["BSHEET"]["关联e_id"] = ""
        s["BSHEET"].loc[target, "匹配状态"] = "已匹配"
        s["BSHEET"].loc[target, "关联e_id"] = str(s["ASHEET"].loc[ai, "编号"])

    def e_id_text(s):
        bid = s["ASHEET"].loc[s["ASHEET"]["match_status"] == "MATCH", "B_ID"].iloc[0]
        idx = s["BSHEET"].index[s["BSHEET"]["B_ID"] == bid][0]
        s["BSHEET"].loc[idx, "关联e_id"] = str(s["BSHEET"].loc[idx, "关联e_id"])

    def b_bogus_unused(s):
        matched = set(s["ASHEET"].loc[s["ASHEET"]["match_status"] == "MATCH", "B_ID"])
        for i in s["BSHEET"].index:
            if s["BSHEET"].at[i, "B_ID"] not in matched and \
                    not str(s["BSHEET"].at[i, "匹配状态"]).startswith("未参与匹配"):
                s["BSHEET"].loc[i, "匹配状态"] = "BOGUS"
                break

    def r705_both_empty(s):
        idx = s["ASHEET"].index[s["ASHEET"]["match_rule"] != config.RULE_STAGE2][0]
        s["ASHEET"].loc[idx, "match_rule"] = config.RULE_STAGE2

    muts = (drop_b, alter_a, bogus, nonmatch_value, r705_rule,
            b_id_empty, b_id_duplicate, b_id_shift, e_id_wrong, b_status_wrong,
            a_reason_empty, hard_conflict_swap, e_id_text, r705_both_empty)
    for i, mut in enumerate(muts):
        bad = _variant(out, d / f"bad{i}.xlsx", mut)
        try:
            st.main(["--input-a", str(a_path), "--input-b", str(b_path), "--output", str(bad)])
        except SystemExit as exc:
            assert exc.code != 0
        else:
            raise AssertionError(f"selftest 未拦截变体 {mut.__name__}")

    # CLI exit code（真实 xlsx）
    good = subprocess.run(
        [str(VENV_PY), "-B", str(Path(config.__file__).parent / "selftest_new_schema.py"),
         "--input-a", str(a_path), "--input-b", str(b_path), "--output", str(out)],
        cwd=str(Path(config.__file__).parent), capture_output=True, text=True,
        encoding="utf-8")
    assert good.returncode == 0, good.stdout + good.stderr
    assert "SELFTEST OK" in good.stdout
    bad = _variant(out, d / "cli_bad.xlsx", bogus)
    r = subprocess.run(
        [str(VENV_PY), "-B", str(Path(config.__file__).parent / "selftest_new_schema.py"),
         "--input-a", str(a_path), "--input-b", str(b_path), "--output", str(bad)],
        cwd=str(Path(config.__file__).parent), capture_output=True, text=True,
        encoding="utf-8")
    assert r.returncode != 0
    assert "错误" in (r.stdout + r.stderr)

def test_k02_match_hit_field_notes(tmp_path, monkeypatch):
    d = Path(tmp_path) / "k02"
    d.mkdir(parents=True, exist_ok=True)
    a = f.make_a_table([
        {"school_id": "测试大学", "province": "130000", "major_name": "专业一"},
        {"school_id": "测试大学", "province": "130000", "major_name": "专业二"},
    ])
    a["批次类型"] = "普通类"
    a["专业标签"] = ["师范", ""]
    a["性别要求"] = ["1", "0"]
    a["专业层次"] = "本科"
    a["编号"] = [1, 2]
    b = f.make_b_table([
        {"major_name": "专业一", "batch": "本科批"},
        {"major_name": "专业二", "batch": "本科批"},
    ])
    b["院校"] = "测试大学"; b["省份"] = "河北"
    b["标签"] = ["师范", ""]
    b[config.B_GENDER_COLUMN] = ["男", ""]
    _ap, _bp, out = _run(d, monkeypatch, a, b, "k02.xlsx")
    sa = pd.read_excel(out, sheet_name="ASHEET", dtype=object,
                       keep_default_na=False, na_values=[])
    first = sa[sa["match_status"] == "MATCH"].iloc[0]
    desc = str(first["reason_desc"])
    assert "专业标签一致" in desc and "性别一致" in desc
    second = sa[(sa["match_status"] == "MATCH") & (sa["专业标签"].astype(str) == "")]
    if len(second):
        desc2 = str(second.iloc[0]["reason_desc"])
        assert "专业标签一致" not in desc2 and "性别一致" not in desc2
