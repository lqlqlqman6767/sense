# -*- coding: utf-8 -*-
"""t22 M04：A 专业标签唯一来源、旧专业性质仅保真输出。"""
from pathlib import Path

import pandas as pd
import pytest

import config
import loader
import main as app
from tests import factories as f


def _run(tmp_path, monkeypatch, a, b, name="out.xlsx"):
    d = Path(tmp_path); d.mkdir(parents=True, exist_ok=True)
    a.to_excel(d / "A.xlsx", index=False); b.to_excel(d / "B.xlsx", index=False)
    batch = f.write_a_batch_csv(d, f.make_a_batch_df([("130000", 2026, "本科批", "1")]))
    prov = f.write_province_batch_xlsx(d, f.make_province_batch_df([("130000", "本科批")]))
    for k, v in (("A_BATCH_TABLE", batch), ("PROVINCE_BATCH_LIST", prov),
                 ("OUTPUT", d / name), ("KEYWORD_REPORT", d / "kw.csv"),
                 ("PREVIEW_OUTPUT_DIR", d / "pv"), ("TESTTMP_DIR", d / "tmp"),
                 ("BASELINE_DIR", d / "base")):
        monkeypatch.setattr(config, k, v)
    out = d / name
    app.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
              "--output", str(out)])
    return out


def _a(label, old=None):
    a = f.make_a_table([{"school_id": "测试大学", "province": "130000", "major_name": "药学"}])
    a["批次类型"] = ["普通类"]
    a["专业标签"] = [label]
    a["专业层次"] = ["本科"]
    a["编号"] = [1]
    if old is not None:
        a["专业性质"] = [old]
    return a


def _b(tag):
    b = f.make_b_table([{"major_name": "药学", "batch": "本科批"}])
    b["院校"] = ["测试大学"]; b["省份"] = ["河北"]; b["标签"] = [tag]
    return b


def _row(out):
    sa = pd.read_excel(out, sheet_name="ASHEET", dtype=object,
                       keep_default_na=False, na_values=[])
    return sa.iloc[0]


def test_m04a_label_wins_over_old_nature(tmp_path, monkeypatch):
    row = _row(_run(tmp_path / "a1", monkeypatch, _a("师范", "中外合作"), _b("师范")))
    assert row["match_status"] == "MATCH"
    row = _row(_run(tmp_path / "a2", monkeypatch, _a("中外合作", "师范"), _b("师范")))
    assert row["match_status"] == "UNMATCH" and row["reason"] == "U04"


def test_m04b_r705_by_new_label_only(tmp_path, monkeypatch):
    # 双非空一致，旧性质空/非空都不 R705
    for old in ("", "中外合作"):
        row = _row(_run(tmp_path / f"n{old or 'e'}", monkeypatch, _a("师范", old), _b("师范")))
        assert row["match_rule"] != config.RULE_STAGE2 and config.RISK_PROF_EMPTY not in str(row["reason_desc"])
    # 新标签单侧空 → R705，即使旧性质非空
    row = _row(_run(tmp_path / "one1", monkeypatch, _a("", "师范"), _b("师范")))
    assert row["match_rule"] == config.RULE_STAGE2 and config.RISK_PROF_EMPTY in str(row["risk"])
    row = _row(_run(tmp_path / "one2", monkeypatch, _a("师范", "中外合作"), _b("")))
    assert row["match_rule"] == config.RULE_STAGE2
    # 双标签空 → 不 R705，即使旧性质非空
    row = _row(_run(tmp_path / "empty", monkeypatch, _a("", "师范"), _b("")))
    assert row["match_rule"] != config.RULE_STAGE2


def test_m04c_old_nature_does_not_change_output(tmp_path, monkeypatch):
    base_a = f.make_a_table([
        {"school_id": "测试大学", "province": "130000", "major_name": "专业一"},
        {"school_id": "测试大学", "province": "130000", "major_name": "专业一"},
    ])
    base_a["批次类型"] = "普通类"; base_a["专业标签"] = ["师范", "师范"]
    base_a["专业层次"] = "本科"; base_a["编号"] = [1, 2]
    base_a["专业性质"] = ["", "中外合作"]
    b = f.make_b_table([{"major_name": "专业一", "batch": "本科批"}])
    b["院校"] = "测试大学"; b["省份"] = "河北"; b["标签"] = ["师范"]
    base = _run(tmp_path / "base", monkeypatch, base_a.copy(), b.copy())
    sheets_base = pd.read_excel(base, sheet_name=None, dtype=object,
                                keep_default_na=False, na_values=[])
    assert len(sheets_base["ASHEET"]) > 0
    variants = {
        "change": base_a.assign(专业性质=["修改", "另一"]),
        "blank": base_a.assign(专业性质=["", ""]),
        "drop": base_a.drop(columns=["专业性质"]),
    }
    for name, a in variants.items():
        out = _run(tmp_path / name, monkeypatch, a, b.copy())
        sheets = pd.read_excel(out, sheet_name=None, dtype=object,
                               keep_default_na=False, na_values=[])
        for sheet in ("ASHEET", "BSHEET", "匹配表"):
            x, y = sheets_base[sheet], sheets[sheet]
            cols = [c for c in x.columns if c != "专业性质"]
            assert list(cols) == [c for c in y.columns if c != "专业性质"]
            for c in cols:
                for i in range(len(x)):
                    assert type(x.at[i, c]) is type(y.at[i, c]) and str(x.at[i, c]) == str(y.at[i, c]), (name, sheet, c, i)


def test_m04d_missing_new_label_early_and_old_missing_ok(tmp_path, monkeypatch, capsys):
    a = _a("师范", "中外合作").drop(columns=["专业标签"])
    b = _b("师范")
    d = Path(tmp_path) / "bad"; d.mkdir(exist_ok=True)
    a.to_excel(d / "A.xlsx", index=False); b.to_excel(d / "B.xlsx", index=False)
    with pytest.raises(loader.FatalDataError) as err:
        _run(d, monkeypatch, a, b, "bad.xlsx")
    assert "A 表：专业标签" in str(err.value)
    assert not (d / "bad.xlsx").exists()

    a2 = _a("师范", "中外合作").drop(columns=["专业性质"])
    out = _run(tmp_path / "good", monkeypatch, a2, b.copy())
    msg = capsys.readouterr().out
    assert "专业性质" not in msg
    sa = pd.read_excel(out, sheet_name="ASHEET", dtype=object)
    assert "专业性质" not in sa.columns
    assert "专业标签" in sa.columns
