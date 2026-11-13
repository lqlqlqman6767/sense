# -*- coding: utf-8 -*-
"""t18：Req10 输入契约、严格 selftest、禁用字段不变性。"""
from pathlib import Path

import pandas as pd
import pytest

import config
import loader
import main as app
import normalizer
import selftest_new_schema as selftest
from tests import factories as f


def _write_tables(root, a_extra=True, b_extra=True):
    root = Path(root)
    a = f.make_a_table([
        {"school_id": "1001", "province": "130000", "major_name": "法学"},
        {"school_id": "1002", "province": "130000", "major_name": "汉语言文学"},
    ])
    a["批次类型"] = ["普通类", "提前批"]
    a["专业标签"] = ["师范类;中外合作", ""]
    a["编号"] = [10001, 10002]
    if a_extra:
        a["招生类型"] = ["普通类", "地方专项"]
    b = f.make_b_table([
        {"major_name": "法学", "major_code": "01", "batch": "本科批", "最高分": 600,
         "最低分": 580, "最低分位次": 12345},
        {"major_name": "汉语言文学", "major_code": "02", "batch": "本科批"},
    ])
    b["标签"] = ["师范类", "中外合作"]
    if b_extra:
        b["招生类型"] = ["统招", "统招"]
        b["计划性质"] = ["非定向", "非定向"]
    a_path = root / "A.xlsx"
    b_path = root / "B.xlsx"
    a.to_excel(a_path, index=False)
    b.to_excel(b_path, index=False)
    return a_path, b_path


def _run_main(tmp_path, monkeypatch, a_path, b_path, out_name="out.xlsx"):
    out = Path(tmp_path) / out_name
    batch = f.write_a_batch_csv(tmp_path, f.make_a_batch_df([
        ("130000", 2026, "本科批", "1")]))
    prov = f.write_province_batch_xlsx(tmp_path, f.make_province_batch_df([
        ("130000", "本科批")]))
    monkeypatch.setattr(config, "A_BATCH_TABLE", batch)
    monkeypatch.setattr(config, "PROVINCE_BATCH_LIST", prov)
    monkeypatch.setattr(config, "OUTPUT", out)
    monkeypatch.setattr(config, "KEYWORD_REPORT", Path(tmp_path) / "kw.csv")
    monkeypatch.setattr(config, "PREVIEW_OUTPUT_DIR", Path(tmp_path) / "pv")
    monkeypatch.setattr(config, "TESTTMP_DIR", Path(tmp_path) / "tmp")
    monkeypatch.setattr(config, "BASELINE_DIR", Path(tmp_path) / "base")
    app.main(["--input-a", str(a_path), "--input-b", str(b_path), "--output", str(out)])
    return out


def _cells_equal(a, b):
    if pd.isna(a) and pd.isna(b):
        return True
    return str(a) == str(b) and type(a) is type(b)


def _compare_outputs(out1, out2, ignore_by_sheet):
    s1 = pd.read_excel(out1, sheet_name=None, dtype=object)
    s2 = pd.read_excel(out2, sheet_name=None, dtype=object)
    for name in ("ASHEET", "BSHEET", "匹配表"):
        d1, d2 = s1[name], s2[name]
        ignore = set(ignore_by_sheet.get(name, ()))
        c1 = [c for c in d1.columns if c not in ignore]
        c2 = [c for c in d2.columns if c not in ignore]
        assert c1 == c2, f"{name} 列不一致"
        for c in c1:
            for i in range(len(d1)):
                assert _cells_equal(d1.at[i, c], d2.at[i, c]), \
                    f"{name}.{c} 第 {i+2} 行不一致：{d1.at[i, c]!r} != {d2.at[i, c]!r}"


def test_req10_missing_and_collision_fail_before_processing(tmp_path, monkeypatch, capsys):
    root = Path(tmp_path)
    bad_a = f.make_a_table([{"special_name": "法学"}])
    bad_a = bad_a.drop(columns=["专业标签", "编号"])
    bad_a["reason"] = ["x"]           # 与输出原因列重名
    bad_a.to_excel(root / "badA.xlsx", index=False)
    bad_b = f.make_b_table([{"major_name": "法学"}])
    bad_b.to_excel(root / "badB.xlsx", index=False)

    called = []
    monkeypatch.setattr(loader, "filter_b", lambda *a, **k: called.append("filter_b"))
    monkeypatch.setattr(normalizer, "split_scope", lambda *a, **k: called.append("split_scope"))
    monkeypatch.setattr(app, "write_output", lambda *a, **k: called.append("write_output"))
    out_dir = root / "products"
    out_dir.mkdir(exist_ok=True)
    before = sorted(p.name for p in out_dir.iterdir())

    with pytest.raises(loader.FatalDataError) as err:
        app.main(["--input-a", str(root / "badA.xlsx"),
                  "--input-b", str(root / "badB.xlsx"),
                  "--output", str(out_dir / "out.xlsx")])
    msg = str(err.value)
    assert "缺少必需列" in msg and "A 表：专业标签" in msg and "A 表：批次类型" in msg \
        and "A 表：编号" in msg and "B 表：标签" in msg
    assert "A 表原始列与输出保留列重名" in msg and "A 表：reason" in msg
    assert called == []
    assert sorted(p.name for p in out_dir.iterdir()) == before
    assert not (out_dir / "out.xlsx").exists()


def test_contract_accepts_stripped_headers_and_empty_columns():
    a = [" 生源地 ", "院校名称", "专业标签", "批次类型", "编号"]
    b = ["院校", "省份", "标签", "批次"]
    assert loader.validate_input_contract(a, b) is True


def test_selftest_strict_exit_codes(tmp_path, monkeypatch, capsys):
    good_dir = Path(tmp_path) / "good"
    good_dir.mkdir(exist_ok=True)
    a_path, b_path = _write_tables(good_dir)
    out = _run_main(good_dir, monkeypatch, a_path, b_path)

    assert selftest.main(["--input-a", str(a_path), "--input-b", str(b_path),
                          "--output", str(out)]) == 0
    assert "SELFTEST OK" in capsys.readouterr().out

    with pytest.raises(SystemExit) as e1:
        selftest.main(["--input-a", str(good_dir / "missing.xlsx"),
                       "--input-b", str(b_path), "--output", str(out)])
    assert e1.value.code != 0

    bad = good_dir / "bad_out.xlsx"
    with pd.ExcelWriter(bad) as w:
        pd.DataFrame({"x": [1]}).to_excel(w, sheet_name="ASHEET", index=False)
    with pytest.raises(SystemExit) as e2:
        selftest.main(["--input-a", str(a_path), "--input-b", str(b_path),
                       "--output", str(bad)])
    assert e2.value.code != 0


def test_disabled_fields_do_not_change_business_output(tmp_path, monkeypatch, capsys):
    root = Path(tmp_path)
    base_dir = root / "base"
    base_dir.mkdir(exist_ok=True)
    a_path, b_path = _write_tables(base_dir)
    out0 = _run_main(base_dir, monkeypatch, a_path, b_path, "base.xlsx")
    capsys.readouterr()

    variants = []
    # A 招生类型：改值 / 置空 / 移除
    for name, mutate in (
        ("a_change", lambda a, b: (a.assign(招生类型=["完全不同的类型", ""]), b)),
        ("a_blank", lambda a, b: (a.assign(招生类型=["", ""]), b)),
        ("a_drop", lambda a, b: (a.drop(columns=["招生类型"]), b)),
        ("b_change", lambda a, b: (a, b.assign(招生类型=["改写", ""], 计划性质=["定向", ""]))),
        ("b_blank", lambda a, b: (a, b.assign(招生类型=["", ""], 计划性质=["", ""]))),
        ("b_drop", lambda a, b: (a, b.drop(columns=["招生类型", "计划性质"]))),
        ("b_type_change", lambda a, b: (a, b.assign(招生类型=["改写", ""]))),
        ("b_type_blank", lambda a, b: (a, b.assign(招生类型=["", ""]))),
        ("b_type_drop", lambda a, b: (a, b.drop(columns=["招生类型"]))),
        ("b_plan_change", lambda a, b: (a, b.assign(计划性质=["定向", ""]))),
        ("b_plan_blank", lambda a, b: (a, b.assign(计划性质=["", ""]))),
        ("b_plan_drop", lambda a, b: (a, b.drop(columns=["计划性质"]))),
        ("both", lambda a, b: (a.assign(招生类型=["X", "Y"]),
                               b.assign(招生类型=["Z", ""], 计划性质=["P", ""]))),
    ):
        d = root / name
        d.mkdir(exist_ok=True)
        a = pd.read_excel(a_path, dtype=object)
        b = pd.read_excel(b_path, dtype=object)
        a2, b2 = mutate(a, b)
        ap, bp = d / "A.xlsx", d / "B.xlsx"
        a2.to_excel(ap, index=False)
        b2.to_excel(bp, index=False)
        out = _run_main(d, monkeypatch, ap, bp, f"{name}.xlsx")
        variants.append((name, out, a2, b2))

    for name, out, a2, b2 in variants:
        ignore = {"ASHEET": {"招生类型"}, "匹配表": {"招生类型"},
                  "BSHEET": {"招生类型", "计划性质"}}
        _compare_outputs(out0, out, ignore)
        warned = capsys.readouterr().out
        assert "招生类型" not in warned and "计划性质" not in warned

def test_b_keyword_optional_warns_once_and_not_added_to_output(tmp_path, monkeypatch, capsys):
    d = Path(tmp_path) / "nokw"
    d.mkdir(exist_ok=True)
    a_path, b_path = _write_tables(d)
    a = pd.read_excel(a_path, dtype=object)
    b = pd.read_excel(b_path, dtype=object)
    for df, path in ((a, d / "A.xlsx"), (b.drop(columns=["关键字"]), d / "B.xlsx")):
        df.to_excel(path, index=False)
    out = _run_main(d, monkeypatch, d / "A.xlsx", d / "B.xlsx", "nokw.xlsx")
    text = capsys.readouterr().out
    assert text.count("关键字") == 1
    assert out.is_file()
    bsheet = pd.read_excel(out, sheet_name="BSHEET", dtype=object)
    assert "关键字" not in bsheet.columns

def test_k03_optional_columns_do_not_fail_selftest(tmp_path, monkeypatch, capsys):
    d = Path(tmp_path) / "opt"
    d.mkdir(exist_ok=True)
    a_path, b_path = _write_tables(d)
    a = pd.read_excel(a_path, dtype=object).drop(columns=["科类", "专业代码", "专业组代码", "专业备注"])
    b = pd.read_excel(b_path, dtype=object).drop(columns=["科类", "专业代码"])
    a.to_excel(d / "A.xlsx", index=False)
    b.to_excel(d / "B.xlsx", index=False)
    out = _run_main(d, monkeypatch, d / "A.xlsx", d / "B.xlsx", "opt.xlsx")
    capsys.readouterr()
    assert selftest.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
                          "--output", str(out)]) == 0


def test_k03_missing_a_batch_is_silent(tmp_path, monkeypatch, capsys):
    d = Path(tmp_path) / "nobatch"
    d.mkdir(exist_ok=True)
    a_path, b_path = _write_tables(d)
    a = pd.read_excel(a_path, dtype=object).drop(columns=["批次"])
    a.to_excel(d / "A.xlsx", index=False)
    out = _run_main(d, monkeypatch, d / "A.xlsx", b_path, "nobatch.xlsx")
    msg = capsys.readouterr().out
    assert "标准字段=batch" not in msg and "缺少列：标准字段=batch" not in msg
    sa = pd.read_excel(out, sheet_name="ASHEET", dtype=object)
    assert "批次" not in sa.columns
