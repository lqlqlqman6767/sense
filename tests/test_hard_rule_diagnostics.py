# -*- coding: utf-8 -*-
"""硬规则诊断 CSV 与 U04 明细的单元测试（合成帧，不读真实数据）。"""
import types

import numpy as np
import pandas as pd

import config
import hard_rules as hr
import hard_rules_pipeline as hrp
import main


def test_hard_rule_names_align_per_pair():
    import conflict_check
    A_std = pd.DataFrame({
        "prof_set": [frozenset({"师范"}), frozenset()],
        "batch_nature": ["普通类", "普通类"],
    })
    B_std = pd.DataFrame({
        "prof_set": [frozenset({"中外合作"}), frozenset({"中外合作"})],
        "batch_nature": ["提前批", None],
    })
    names = conflict_check._hard_rule_names(A_std, B_std, [0, 1], [0, 1], "standard")
    # 2026-12-09：B 有标签、A 无标签 -> 也判冲突
    assert names == ["专业标签|批次性质", "专业标签"]
    claim = conflict_check._hard_rule_names(A_std, B_std, [0, 1], [0, 1], "claim")
    assert claim == ["专业标签|批次性质", "专业标签"]


def test_nan_batch_nature_is_unknown_not_conflict():
    assert not hr.batch_conflict("普通类", np.nan)
    assert not hr.batch_conflict(np.nan, "提前批")
    assert not hr.batch_conflict(None, "提前批")
    assert hr.batch_conflict("普通类", "提前批")


def _outcome():
    a = pd.DataFrame({
        "专业标签": ["师范; 中外合作", None, "国家专项"],
        "批次类型": ["普通类", "提前批", None],
    })
    b = pd.DataFrame({
        "标签": ["中外合作", None],
        "批次": ["普通批", "提前批"],
        "b_id": ["B_00000002", "B_00000003"],
    })
    return types.SimpleNamespace(
        A_scope_raw=a, B_all_raw=b,
        hard_rule_records={"stage1": {"rejected": {
            0: [("B_00000003", ("专业标签", "批次性质"))],
            2: [("B_00000002", ("批次性质",))],
        }}},
    )


def test_hard_rule_diagnostics_files(tmp_path):
    out = _outcome()
    value_csv, elim_csv = main.write_hard_rule_diagnostics(out, tmp_path / "匹配结果_陕西.xlsx")
    assert value_csv.name == "硬规则取值对照_陕西.csv"
    assert elim_csv.name == "硬规则淘汰统计_陕西.csv"

    value = pd.read_csv(value_csv, dtype=object)
    assert list(value.columns) == ["规则", "取值", "A侧行数", "B侧行数", "仅一侧出现"]
    assert ("专业标签", "（空）") in set(zip(value["规则"], value["取值"]))
    assert ("批次性质", "普通批") in set(zip(value["规则"], value["取值"]))
    rows = value.set_index(["规则", "取值"])
    assert int(rows.loc[("专业标签", "中外合作"), "A侧行数"]) == 1
    assert int(rows.loc[("专业标签", "中外合作"), "B侧行数"]) == 1
    assert rows.loc[("批次性质", "普通批"), "仅一侧出现"] == "是"

    elim = pd.read_csv(elim_csv, dtype=object)
    assert list(elim.columns) == ["规则", "淘汰候选对数", "涉及A数", "涉及B数"]
    assert elim["规则"].tolist() == ["专业标签", "批次性质"]
    by = elim.set_index("规则")
    assert int(by.loc["专业标签", "淘汰候选对数"]) == 1
    assert int(by.loc["批次性质", "淘汰候选对数"]) == 2
    assert int(by.loc["批次性质", "涉及A数"]) == 2


def test_apply_u04_detail_and_limit():
    A_std = pd.DataFrame({"a_pos": [0, 1], "a_row": [2, 3],
                          "school_id": ["1", "1"], "province": ["河北", "河北"],
                          "major_name": ["法学", "法学"], "major_base": ["法学", "法学"],
                          "prof_set": [frozenset(), frozenset()],
                          "batch_nature": [None, None]})
    B_std = pd.DataFrame({"b_id": ["B_00000002", "B_00000003", "B_00000004"]})
    cs = types.SimpleNamespace(edges=pd.DataFrame({"a_pos": [], "b_pos": [], "b_id": [],
                                                   "recall_mask": []}))
    final = pd.DataFrame({
        "status": ["UNMATCH", "UNMATCH"], "bi": [None, None], "rule": [None, None],
        "level": [None, None], "reason": ["U01", "U01"], "reason_detail": [(), ()],
        "risk": [(), ()], "assignable": [False, False],
    })
    rec = {"evaluated": {0: 8}, "rejected": {0: [
        (f"B_{i:08d}", ("专业标签", "批次性质")) for i in range(2, 10)]}}
    out = hrp.apply_u04(final, rec, cs, limit=5)
    row = out.iloc[0]
    assert row["status"] == "UNMATCH" and row["reason"] == "U04"
    text = row["reason_detail"]
    assert text.startswith("被淘汰候选 8 个")
    assert "专业标签" in text and "批次性质" in text
    # 只列前 5 个 B_ID，且写总数
    assert text.count("B_00000") == 5
    assert "共 8 个" in text
    # MATCH 行不被改写
    final2 = final.copy()
    final2.at[1, "status"] = "MATCH"
    out2 = hrp.apply_u04(final2, {"evaluated": {1: 3}, "rejected": {}}, cs)
    assert out2.at[1, "status"] == "MATCH"

def test_k04f_value_csv_scope_dedup_bom_and_illegal_batch(tmp_path):
    out = _outcome()
    out.A_scope_raw.loc[0, "专业标签"] = "师范;师范;中外合作"
    out.A_scope_raw.loc[0, "批次类型"] = "本科批（非法原值）"
    value_csv, elim_csv = main.write_hard_rule_diagnostics(out, tmp_path / "匹配结果_边界.xlsx")
    raw = value_csv.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert value_csv.name.endswith("_边界.csv") and value_csv.parent == tmp_path
    value = pd.read_csv(value_csv, dtype=object)
    rows = value.set_index(["规则", "取值"])
    assert int(rows.loc[("专业标签", "师范"), "A侧行数"]) == 1  # 重复集合值只计一次
    assert any("非法原值" in str(v) for v in value["取值"])
    elim = pd.read_csv(elim_csv, dtype=object)
    assert elim["规则"].tolist() == ["专业标签", "批次性质"]
    assert len(elim) == 2
    for c in ("淘汰候选对数", "涉及A数", "涉及B数"):
        assert elim[c].map(lambda x: int(x) >= 0).all()
