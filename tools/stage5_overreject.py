# -*- coding: utf-8 -*-
"""阶段 5 多拒绝基线：只记录、不拒绝的 remedy guard。"""
from __future__ import annotations

import sys
import csv
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import config
import conflict_check
import loader
import main
import plan_tags


def run_one(name, input_a, input_b):
    config.validate_config()
    plan_dict = plan_tags.load_plan_tag_dict()
    a_batch = loader.read_a_batch_table(config.A_BATCH_TABLE)
    prov_list = loader.read_province_batch_list(config.PROVINCE_BATCH_LIST, config.PROVINCE_BATCH_SHEET)
    B = loader.assign_b_ids(loader.read_table(input_b, config.SHEET_B))
    loader.check_columns(B, config.B_COLUMNS, "B")
    B, _ = loader.filter_b(B)
    A = loader.read_table(input_a, config.SHEET_A)
    loader.check_columns(A, config.A_COLUMNS, "A")
    A = loader.add_a_derived_columns(A)

    records = []

    def audit(stage, A_std, B_std, a_pos, b_pos):
        c = conflict_check.check_pair(A_std, B_std, int(a_pos), int(b_pos))
        records.append((stage, int(a_pos), int(b_pos), c.unreleased))
        return True

    main.run_matching(A, B, a_batch, prov_list, config,
                      plan_dict=plan_dict, remedy_guard=audit)
    cnt = Counter(stage for stage, *_ in records)
    print(name, "total", len(records))
    for stage in ("review_fallback", "review_second", "last_pair"):
        print(f"  {stage}: {cnt.get(stage, 0)}")
    out = Path("output/_testtmp") / f"stage5_overreject_{name}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["阶段", "a_pos", "b_pos", "未放行冲突清单"])
        for stage, ap, bp, unreleased in records:
            w.writerow([stage, ap, bp, "|".join(unreleased)])
    print("明细:", out)
    return records


if __name__ == "__main__":
    run_one("陕西", "data/陕西招生计划.xlsx", "data/院校官网陕西数据.xlsx")
    run_one("辽宁", "data/辽宁招生计划.xlsx", "data/院校官网辽宁数据.xlsx")
