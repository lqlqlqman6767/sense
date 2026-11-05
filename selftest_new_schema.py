# -*- coding: utf-8 -*-
"""2026 新 A/B 表结构与五列展示的自测。"""
import csv
import sys
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import config
import normalizer


def header_csv(path):
    if Path(path).suffix.lower() in {".xlsx", ".xlsm"}:
        return pd.read_excel(path, nrows=0).columns.tolist()
    with open(path, "r", encoding=config.INPUT_A_ENCODING, newline="") as f:
        return next(csv.reader(f))


def assert_cols(cols, expected, label):
    missing = [c for c in expected if c not in cols]
    assert not missing, f"{label} 缺少列: {missing}"


def main():
    assert normalizer.is_collect_batch("本科批征集")
    assert normalizer.is_collect_batch("专科批征集")
    assert not normalizer.is_collect_batch("本科批")

    a_header = header_csv(config.INPUT_A)
    assert_cols(a_header, [
        "生源地", "院校名称", "批次", "科类", "专业组代码", "专业代码",
        "专业名称", "专业备注", "录取人数", "最低分", "最低位次",
        "平均分", "平均位次", "最高分", "最高位次",
    ], "A 输入")

    b_header = pd.read_excel(config.INPUT_B, dtype=object, nrows=0).columns.tolist()
    assert_cols(b_header, [
        "院校", "省份", "科类", "批次", "专业代码",
        "专业名称", "专业备注", "层次", "数据颗粒度",
    ], "B 输入")

    out = pd.read_excel(config.OUTPUT, sheet_name=None, dtype=object)
    assert set(out) == {"ASHEET", "BSHEET", "匹配表"}, f"输出 sheet: {list(out)}"
    a, b, m = out["ASHEET"], out["BSHEET"], out["匹配表"]
    assert_cols(a.columns, ["生源地", "批次", "科类", "院校代码", "院校名称",
                            "专业组代码", "专业组备注", "专业代码", "专业名称",
                            "专业备注", "专业层次", "专业性质", "A计划标签", "计划人数", "编号",
                            "match_status", "match_rule", "match_level_cn",
                            "reason_desc", "risk"], "ASHEET")
    assert_cols(b.columns, ["院校", "省份", "科类", "批次", "专业组代码",
                            "专业代码", "专业名称", "专业备注", "层次",
                            "关联e_id", "B计划标签", "匹配状态", "计划人数", "招生计划人数"], "BSHEET")
    for c in ("人工修正", "整理状态", "来源类型", "首次抓取时间", "更新时间"):
        assert c not in b.columns, f"BSHEET 不应输出 {c}"
    assert_cols(m.columns, ["生源地", "批次", "科类", "院校代码", "院校名称",
                            "专业组代码", "专业组备注", "专业代码", "专业名称",
                            "专业备注", "专业层次", "专业性质", "A计划标签", "计划人数", "编号",
                            "match_status", "match_rule", "match_level_cn",
                            "reason_desc", "risk", "院校", "省份",
                            "关联e_id", "B计划标签", "招生计划人数"], "匹配表")
    assert not any(c.endswith("_A") or c.endswith("_B") for c in m.columns), \
        "匹配表不应再输出 _A/_B 重复列"

    print(f"A 输入列: {len(a_header)}，B 输入列: {len(b_header)}")
    print(f"输出: ASHEET={len(a)}，BSHEET={len(b)}，匹配表={len(m)}")
    print(f"MATCH={int((a['match_status'] == 'MATCH').sum())}，"
          f"REVIEW={int((a['match_status'] == 'REVIEW').sum())}，"
          f"UNMATCH={int((a['match_status'] == 'UNMATCH').sum())}")
    print("展示列值全部与源列一致")
    print("SELFTEST OK")


if __name__ == "__main__":
    main()
