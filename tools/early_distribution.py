# -*- coding: utf-8 -*-
"""B 提前标记分布与“旧=是、新≠是”统计。"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import config  # noqa: E402
import loader  # noqa: E402
import normalizer  # noqa: E402


def main():
    B = loader.assign_b_ids(loader.read_table(config.INPUT_B, config.SHEET_B))
    prov = B[config.B_COLUMNS["province"]]
    batch = B[config.B_COLUMNS["batch"]]
    std_prov = normalizer.vec_map(prov, normalizer.norm_province_name)
    old = []
    new = []
    for p, b in zip(std_prov, batch):
        chain = normalizer._batch_chain_core(p, b, None)
        old.append(chain[3])
        new.append(normalizer.b_early_flag(p, b))
    rows = []
    for p, o, n in zip(std_prov, old, new):
        rows.append({"省份": p, "旧": o, "新": n})
    df = pd.DataFrame(rows)
    summary = df.groupby(["省份", "新"], dropna=False).size().reset_index(name="行数")
    out = BASE / "output" / "_testtmp" / "B提前标记分布.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    summary.to_csv(out, index=False, encoding="utf-8-sig")
    diff = sum(1 for o, n in zip(old, new) if o == "是" and n != "是")
    print(summary.to_string(index=False))
    print("旧=是、新≠是行数:", diff)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
