# -*- coding: utf-8 -*-
"""输出层改版（Req 11–14）测试：ASHEET/BSHEET/匹配表的列集合与对应关系。"""
import pandas as pd

import config
import loader
import main as app
from tests import factories as f

REASON_COLUMNS = ["match_status", "match_rule", "match_level_cn", "reason", "reason_desc", "risk", "B_ID"]
NEW_COLUMNS = ["新最高", "新最低", "新最低位次"]


def _run():
    a = f.make_a_table([
        {"special_name": "法学", "batch_type": "1"},
        {"special_name": "不存在专业"},
        {"special_name": None},
        {"school_id": "9999", "special_name": "法学"},
    ])
    a["专业标签"] = ["师范类;中外合作", None, None, None]
    b_raw = loader.assign_b_ids(f.make_b_table([{"major_name": "法学", "最高分": 600, "最低分": 580, "最低分位次": 12345}]))
    reasons = loader.filter_reasons(b_raw)
    b_kept, _ = loader.filter_b(b_raw)
    outcome = app.run_matching(a, b_kept, f.batch_table(), None, config)
    outcome.B_all_raw = b_raw
    outcome.b_filter_reasons = reasons
    outcome.a_original_columns = list(a.columns)
    outcome.b_original_columns = [c for c in b_raw.columns if c != "b_id"]
    outcome.sheet_a = app.build_sheet_a(outcome)
    outcome.sheet_b = app.build_sheet_b(outcome)
    outcome.sheet_match = app.build_sheet_match(outcome)
    return outcome


def test_sheet_a_columns_and_bid():
    out = _run()
    assert list(out.sheet_a.columns) == list(out.A_scope_raw.columns) + REASON_COLUMNS
    assert len(out.sheet_a) == 3
    matched = out.sheet_a[out.sheet_a["match_status"] == "MATCH"]
    assert len(matched) == 1
    assert pd.notna(matched.iloc[0]["B_ID"])
    non_match = out.sheet_a[out.sheet_a["match_status"] != "MATCH"]
    assert non_match["B_ID"].isna().all()


def test_sheet_b_columns_and_status():
    out = _run()
    original = [c for c in out.B_all_raw.columns if c != "b_id"]
    assert list(out.sheet_b.columns) == original + ["匹配状态", "关联e_id", "B_ID"]
    assert "b_id" not in out.sheet_b.columns
    assert out.sheet_b["B_ID"].notna().all()
    assert out.sheet_b["B_ID"].is_unique
    matched = out.sheet_a[out.sheet_a["match_status"] == "MATCH"].iloc[0]
    row = out.sheet_b.set_index("B_ID").loc[matched["B_ID"]]
    assert str(row["匹配状态"]) == "已匹配"
    assert str(row["关联e_id"]) == str(matched["编号"])


def test_match_table_all_rows_with_new_columns():
    out = _run()
    _targets = [t for t, _s in config.MATCH_SCORE_TARGETS if t not in out.A_scope_raw.columns]
    assert list(out.sheet_match.columns) == (list(out.A_scope_raw.columns) + _targets
        + list(config.B_OUTPUT_META_COLUMNS) + list(config.MATCH_JUDGMENT_COLUMNS))
    assert len(out.sheet_match) == int((out.sheet_a["match_status"] == "MATCH").sum()) == 1
    for col in NEW_COLUMNS:
        assert col not in out.sheet_match.columns
    for col in config.MATCH_JUDGMENT_COLUMNS:
        assert col in out.sheet_match.columns
