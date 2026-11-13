# -*- coding: utf-8 -*-
"""Assigner：按 B_ID 向量化回填匹配表的三个新列（新最高/新最低/新最低位次）。

只读取 final 的 ``status``、``bi``；只写 Config 中 MATCH_NEW_COLUMNS 定义的三个输出列。
不改动任何判定字段，也不改动 A 的原始列。
"""

import numpy as np
import pandas as pd

import config
import normalizer
from errors import FatalDataError

_MAX_LISTED = 20


def _fmt(values, limit=_MAX_LISTED):
    values = list(values)
    text = ",".join(str(v) for v in values[:limit])
    return text + (f"…（共 {len(values)} 个）" if len(values) > limit else "")


def assign_scores(final: pd.DataFrame, B_std: pd.DataFrame) -> pd.DataFrame:
    """返回 final 的副本，追加三个新列（行数、行序、索引不变）。"""
    pairs = list(config.MATCH_NEW_COLUMNS)
    out_names = [new for new, _src in pairs]
    resolved = []
    for new, src in pairs:
        col = src if src in B_std.columns else (f"B_{src}" if f"B_{src}" in B_std.columns else None)
        if col is None:
            raise FatalDataError(f"赋分失败：B 表缺少来源列 {src}（新列 {new}）")
        resolved.append((new, col))
    sources = [col for _new, col in resolved]

    status = final["status"]
    bi = final["bi"]
    need = ((status == "MATCH") & bi.notna()).to_numpy()

    known = bi.isin(set(B_std["b_id"]))
    bad = need & ~known.to_numpy()
    if bad.any():
        bad_rows = final.loc[bad]
        a_rows = (bad_rows["a_row"].tolist() if "a_row" in bad_rows.columns
                  else bad_rows.index.tolist())
        raise FatalDataError(
            "赋分失败：最终结果中的 B_ID 不在参与匹配的 B 中；"
            f"B_ID={_fmt(sorted(set(bad_rows['bi'])))}；A 行号={_fmt(a_rows)}")

    used = bi[need]
    duplicated = used[used.duplicated()].drop_duplicates()
    if len(duplicated):
        dup_mask = need & bi.isin(set(duplicated)).to_numpy()
        dup_rows = final.loc[dup_mask]
        a_rows = (dup_rows["a_row"].tolist() if "a_row" in dup_rows.columns
                  else dup_rows.index.tolist())
        raise FatalDataError(
            "赋分失败：同一 B_ID 被多条 A 使用；"
            f"B_ID={_fmt(sorted(set(duplicated)))}；A 行号={_fmt(a_rows)}")

    n = len(final)
    right = B_std[["b_id"] + sources].copy()
    left = final.drop(columns=[c for c in out_names if c in final.columns])
    merged = left.merge(right, how="left", left_on="bi", right_on="b_id",
                        validate="many_to_one", suffixes=("", "__b"))
    if len(merged) != n:
        raise FatalDataError(f"赋分合并后行数发生变化：{n} -> {len(merged)}")
    if "b_id" in merged.columns and "b_id" not in left.columns:
        merged = merged.drop(columns=["b_id"])
    merged.index = final.index

    for new, src in resolved:
        values = merged[src].map(normalizer.norm_number)
        merged[new] = pd.to_numeric(values, errors="coerce").where(need, np.nan)
    return merged
