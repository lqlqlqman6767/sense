# -*- coding: utf-8 -*-
"""测试：A 输出删除专业性质，新增专业标签；不修改匹配逻辑。"""
from __future__ import annotations

import pandas as pd

import config
import main as m

ORIGINAL_BUILD_A = m.build_sheet_a

NEW_A_COLUMNS = (
    "生源地", "批次", "科类", "院校代码", "院校名称", "专业组代码",
    "专业组备注", "专业代码", "专业名称", "专业备注", "专业标签",
    "专业层次", "计划人数", "编号", "match_status", "match_rule",
    "match_level_cn", "reason_desc", "risk",
)


def _label(outcome):
    raw = outcome.A_scope_raw.reset_index(drop=True)
    def one(r):
        parts = []
        for c in ("专业组备注", "专业备注"):
            v = r.get(c)
            if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == "":
                continue
            parts.append(str(v).strip())
        return "；".join(parts) if parts else None
    return raw.apply(one, axis=1)


def patched_build_sheet_a(outcome):
    out = ORIGINAL_BUILD_A(outcome).copy()
    out["专业标签"] = _label(outcome)
    if "专业性质" in out.columns:
        out = out.drop(columns=["专业性质"])
    out = out.reindex(columns=list(NEW_A_COLUMNS))
    return out


def main():
    m.build_sheet_a = patched_build_sheet_a
    config.OUTPUT = config.resolve_path("output/test_professional_label.xlsx")
    config.KEYWORD_REPORT = config.resolve_path("output/test_professional_label_keywords.csv")
    raise SystemExit(m.main())


if __name__ == "__main__":
    main()
