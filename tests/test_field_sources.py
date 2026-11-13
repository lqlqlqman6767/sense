# -*- coding: utf-8 -*-
"""t20 S01–S04 字段来源：层级回退、A 批次隔离、无列未知、关键词来源。"""
from pathlib import Path

import pandas as pd
import pytest

import config
import conflict_check
import hard_rules_pipeline as hrp
import main as app
import normalizer as nz
import resolver
from tests import factories as f


def _norm(a, b):
    # 批次对照表只需覆盖 1/2 编码
    table = f.make_a_batch_table([("130000", "1", "本科批"), ("130000", "2", "本科批（专项）")])
    legal = {"河北": {"本科批", "专科批"}}
    aa, _ = nz.normalize_a(a, table, legal, verbose=False)
    bb, _ = nz.normalize_b(b, legal, verbose=False)
    return hrp.attach_fields(aa, bb, a, b, a)


def _a(**kw):
    row = {"school_id": "测试大学", "province": "130000", "major_name": "药学"}
    row.update(kw)
    return f.make_a_table([row])


def _b(**kw):
    row = {"major_name": "药学", "batch": "本科批"}
    row.update(kw)
    return f.make_b_table([row])


def test_s01_layer_primary_secondary_batch():
    b = _b()
    b["层次"] = [""]
    b["层级"] = ["专科"]
    a, bb = _norm(_a(), b)
    assert bb.at[0, "layer"] == "专科"
    b["层次"] = ["本科"]
    b["层级"] = ["专科"]
    a, bb = _norm(_a(), b)
    assert bb.at[0, "layer"] == "本科"
    b["层次"] = [""]
    b["层级"] = [""]
    b["批次"] = ["专科批"]
    a, bb = _norm(_a(), b)
    assert bb.at[0, "layer"] == "专科"
    # A 只读专业层次：缺列/空 → 未知，不回退批次
    a = _a()
    a["专业层次"] = [""]
    a["批次"] = ["1"]
    aa, bb = _norm(a, _b())
    assert aa.at[0, "layer"] is None or pd.isna(aa.at[0, "layer"])
    a["专业层次"] = ["高职本科"]
    aa, bb = _norm(a, _b())
    assert aa.at[0, "layer"] == "本科"


def test_s03_no_column_city_direction_unknown():
    a = _a(**{"专业备注": "面向杭州市就业，临床医学方向"})
    b = _b(**{"关键字": "面向宁波市就业，口腔医学方向"})
    aa, bb = _norm(a, b)
    assert "employment_city" not in (aa.at[0, "remark_struct"] or {})
    assert "training_direction" not in (aa.at[0, "remark_struct"] or {})
    st = resolver.compare_edges(aa, bb, [0], [0])
    assert bool(st["hard_conflict"][0]) is False
    assert conflict_check.check_pair(aa, bb, 0, 0).ok


def test_s04_keyword_common_only_from_designated_sources():
    tag = nz.tag_mask("专项")
    # 合法：A 专业备注 vs B 关键字
    a = _a(**{"专业备注": "专项"})
    b = _b(**{"关键字": "专项"})
    aa, bb = _norm(a, b)
    assert int(resolver.compare_edges(aa, bb, [0], [0])["keyword_common"][0]) == 1
    # A 专业方向、B 批次、专业名称括号均不计入
    for a_kw, b_kw in (
        ({"专业方向": "专项"}, {"关键字": "专项"}),
        ({"专业备注": "专项"}, {"批次": "本科批（专项）"}),
        ({}, {}),
    ):
        a = _a(**a_kw)
        b = _b(**b_kw)
        if not a_kw and not b_kw:
            a = _a()
            a["专业名称"] = ["药学（专项）"]
            b = _b()
            b["专业名称"] = ["药学（专项）"]
        aa, bb = _norm(a, b)
        assert int(resolver.compare_edges(aa, bb, [0], [0])["keyword_common"][0]) == 0


def test_s04_gender_fallback_only_keyword():
    b = f.make_b_table([{"major_name": "药学", "batch": "本科批"}])
    b[config.B_GENDER_COLUMN] = ""
    b["关键字"] = ""
    b["专业备注"] = "仅招女"
    b["批次备注"] = "仅招男"
    bb, _ = nz.normalize_b(b, {"河北": {"本科批"}}, verbose=False)
    assert bb.at[0, "gender"] is None or pd.isna(bb.at[0, "gender"])


# ---------------- S02 完整 main 变形 ----------------

def _run_main(d, monkeypatch, a, b):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    a.to_excel(d / "A.xlsx", index=False)
    b.to_excel(d / "B.xlsx", index=False)
    batch = f.write_a_batch_csv(d, f.make_a_batch_df([("130000", 2026, "本科批", "1")]))
    prov = f.write_province_batch_xlsx(d, f.make_province_batch_df([("130000", "本科批")]))
    for k, v in (("A_BATCH_TABLE", batch), ("PROVINCE_BATCH_LIST", prov),
                 ("OUTPUT", d / "out.xlsx"), ("KEYWORD_REPORT", d / "kw.csv"),
                 ("PREVIEW_OUTPUT_DIR", d / "pv"), ("TMP", d / "tmp"),
                 ("TESTTMP_DIR", d / "tmp"), ("BASELINE_DIR", d / "base")):
        if hasattr(config, k):
            monkeypatch.setattr(config, k, v)
    app.main(["--input-a", str(d / "A.xlsx"), "--input-b", str(d / "B.xlsx"),
              "--output", str(d / "out.xlsx")])
    return pd.read_excel(d / "out.xlsx", sheet_name=None, dtype=object,
                         keep_default_na=False, na_values=[])


def test_s02_a_batch_does_not_change_business_output(tmp_path, monkeypatch):
    base_a = _a()
    base_a["批次类型"] = ["普通类"]
    base_a["专业标签"] = [""]
    base_a["专业层次"] = ["本科"]
    base_a["编号"] = [1]
    base_a["批次"] = ["本科批"]
    base_b = _b()
    base_b["院校"] = ["测试大学"]
    base_b["省份"] = ["河北"]
    base_b["标签"] = [""]

    base = _run_main(tmp_path / "base", monkeypatch, base_a.copy(), base_b.copy())
    assert len(base["ASHEET"]) >= 1, "S02 基线必须有 A_scope 行"
    variants = {
        "collect": "本科批（征集）",
        "layer": "专科批",
        "gender": "本科批（仅招女）",
        "tag": "本科批（专项）",
        "city": "本科批（面向杭州市就业，临床医学方向）",
        "blank": "",
    }
    for name, value in variants.items():
        d = tmp_path / name
        d.mkdir(exist_ok=True)
        a = base_a.copy()
        a["批次"] = [value]
        out = _run_main(d, monkeypatch, a, base_b.copy())
        for sheet in ("ASHEET", "BSHEET", "匹配表"):
            x, y = base[sheet], out[sheet]
            cols = [c for c in x.columns if c != "批次"]
            for c in cols:
                for i in range(len(x)):
                    assert str(x.at[i, c]) == str(y.at[i, c]), f"{name} {sheet}.{c} 行{i}"
    # A 批次列删除：其余业务列仍一致
    d = tmp_path / "drop"
    d.mkdir(exist_ok=True)
    a = base_a.copy().drop(columns=["批次"])
    out = _run_main(d, monkeypatch, a, base_b.copy())
    for sheet in ("ASHEET", "匹配表"):
        x = base[sheet].drop(columns=["批次"])
        assert list(x.columns) == list(out[sheet].columns)
        for c in x.columns:
            for i in range(len(x)):
                assert str(x.at[i, c]) == str(out[sheet].at[i, c])

def test_s02_b_collect_still_blocks_a():
    a = _a()
    a["批次类型"] = ["普通类"]
    a["专业标签"] = [""]
    a["专业层次"] = ["本科"]
    a["编号"] = [1]
    b = _b(**{"批次": "本科批（征集）"})
    b["标签"] = [""]
    aa, bb = _norm(a, b)
    assert bool(aa.at[0, "collect"]) is False
    assert bool(bb.at[0, "collect"]) is True


def test_s03_city_direction_not_hard_in_main(tmp_path, monkeypatch):
    d = Path(tmp_path) / "city"
    d.mkdir(parents=True, exist_ok=True)
    a = _a(**{"专业备注": "面向杭州市就业，临床医学方向"})
    a["批次类型"] = ["普通类"]
    a["专业标签"] = [""]
    a["专业层次"] = ["本科"]
    a["编号"] = [1]
    b = _b(**{"关键字": "面向宁波市就业，口腔医学方向"})
    b["院校"] = ["测试大学"]
    b["省份"] = ["河北"]
    b["标签"] = [""]
    out = _run_main(d, monkeypatch, a, b)
    sa = out["ASHEET"]
    assert sa.at[0, "match_status"] != "UNMATCH" or str(sa.at[0, "reason"]) != "U04"


def test_s04_b_keyword_core_and_gender_not_from_old_columns():
    b = f.make_b_table([{"major_name": "药学", "batch": "本科批"}])
    b[config.B_GENDER_COLUMN] = ""
    b["关键字"] = ""
    b["专业备注"] = "仅招女（专项）"
    b["批次备注"] = "仅招男"
    bb, _ = nz.normalize_b(b, {"河北": {"本科批"}}, verbose=False)
    assert bb.at[0, "remark_major_core"] in (None, "")
    assert bb.at[0, "gender"] is None or pd.isna(bb.at[0, "gender"])

def _match_frame(name_mask=0, keyword_mask=0):
    data = {k: [None] for k in resolver._RESOLVE_ONE_DEFAULTS}
    data.update({"major_name_mask": [name_mask], "keyword_mask": [keyword_mask],
                 "remark_mask": [0]})
    return pd.DataFrame(data, dtype=object)


def test_k01_name_extra_is_lossless_and_strict():
    ex = nz.get_tag_extras()
    names = list(ex.tag_names)
    grouped = {t for _g, _m, members in ex.groups for t in members}
    free = [t for t in names if t not in grouped][:9]
    full = 0
    for t in free:
        full |= 1 << names.index(t)
    one = 1 << names.index(free[0])
    A = _match_frame(full)
    B0 = _match_frame(one)
    B1 = _match_frame(0)
    BB = pd.concat([B0, B1], ignore_index=True)
    st = resolver.compare_edges(A, BB, [0, 0], [0, 1])
    ranks = resolver.encode_keys(st)["rank_code"]
    assert ranks[0] > ranks[1], "多余标签 8 与 9 必须严格有序"
    edges = pd.DataFrame({"a_pos": [0, 0], "b_pos": [0, 1],
                          "b_id": ["B_0", "B_1"], "recall_mask": [1, 1]})
    _, cols = resolver._sorted_edge_arrays(A, BB, edges)
    r = resolver.decide_for_a(0, 2, cols)
    assert r.bi == "B_0"
    # 接近位宽上界：2048 个多余标签必须触发失败而不是静默截断
    huge = 0
    for i in range(2048):
        huge |= 1 << i
    with pytest.raises(AssertionError):
        resolver.compare_edges(_match_frame(huge), _match_frame(0), [0], [0])


def test_k01_cross_a_name_extra_competition():
    ex = nz.get_tag_extras()
    names = list(ex.tag_names)
    base = 1 << names.index([t for t in names if t not in
                             {x for _g, _m, ms in ex.groups for x in ms}][0])
    A1 = _match_frame(base)
    A2 = _match_frame(base | (1 << names.index([t for t in names if t not in
                                                {x for _g, _m, ms in ex.groups for x in ms}][1])))
    for f in (A1, A2):
        f["school_id"] = "1"; f["province"] = "河北"; f["major_name"] = "法学"
    B = _match_frame(0)
    B["b_id"] = "B_1"
    def _decide(A):
        edges = pd.DataFrame({"a_pos": [0], "b_pos": [0], "b_id": ["B_1"], "recall_mask": [1]})
        _, cols = resolver._sorted_edge_arrays(A, B, edges)
        return resolver.decide_for_a(0, 2, cols)
    r1, r2 = _decide(A1), _decide(A2)
    import global_check
    out, _ = global_check.allocate([r1, r2])
    assert out[0].status == "MATCH" and out[1].reason == "U03"


def test_s02_drop_a_batch_keeps_bsheet_equal(tmp_path, monkeypatch):
    # 删 A 批次列时 BSHEET 也必须参与比较（不能连带忽略 B）
    a = _a()
    a["批次类型"] = ["普通类"]
    a["专业标签"] = [""]
    a["专业层次"] = ["本科"]
    a["编号"] = [1]
    a["批次"] = ["本科批"]
    b = _b()
    b["院校"] = ["测试大学"]
    b["省份"] = ["河北"]
    b["标签"] = [""]
    d1, d2 = tmp_path / "x1", tmp_path / "x2"
    d1.mkdir(exist_ok=True); d2.mkdir(exist_ok=True)
    base = _run_main(d1, monkeypatch, a.copy(), b.copy())
    out = _run_main(d2, monkeypatch, a.drop(columns=["批次"]), b.copy())
    assert list(base["ASHEET"].drop(columns=["批次"]).columns) == list(out["ASHEET"].columns)
    for sheet in ("ASHEET", "BSHEET", "匹配表"):
        x, y = base[sheet], out[sheet]
        cols = [c for c in x.columns if c != "批次"]
        assert len(x) == len(y)
        for c in cols:
            for i in range(len(x)):
                assert str(x.at[i, c]) == str(y.at[i, c])
