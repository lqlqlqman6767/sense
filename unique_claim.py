# -*- coding: utf-8 -*-
"""R703 唯一对唯一前置认领。"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

import conflict_check

K = ["school_id", "province", "major_base", "subject", "collect"]


@dataclass(frozen=True)
class ClaimResult:
    pairs: pd.DataFrame
    a_mask: np.ndarray
    b_mask: np.ndarray


def claim_unique(A_std, B_std, release=frozenset(), a_free=None, b_free=None):
    a_ok = A_std.dropna(subset=K[:4]).copy()
    b_ok = B_std.dropna(subset=K[:4]).copy()
    ca = a_ok.groupby(K, sort=False).size()
    cb = b_ok.groupby(K, sort=False).size()
    one = ca[ca == 1].index.intersection(cb[cb == 1].index)
    a_one = a_ok.set_index(K).loc[one].reset_index()
    b_one = b_ok.set_index(K).loc[one].reset_index()
    pair = a_one[K + ["a_pos"]].merge(b_one[K + ["b_pos", "b_id"]], on=K, how="inner")
    pair = pair.sort_values("a_pos").reset_index(drop=True)
    a_mask = np.zeros(len(A_std), dtype=bool)
    b_mask = np.zeros(len(B_std), dtype=bool)
    if len(pair) == 0:
        return ClaimResult(pd.DataFrame(columns=["a_pos", "b_pos", "b_id", "released"]), a_mask, b_mask)
    if a_free is not None:
        pair = pair[np.asarray(a_free)[pair["a_pos"].to_numpy()]]
    if b_free is not None:
        pair = pair[np.asarray(b_free)[pair["b_pos"].to_numpy()]]
    out = []
    a_pos_arr = pair["a_pos"].to_numpy(dtype=np.int64)
    b_pos_arr = pair["b_pos"].to_numpy(dtype=np.int64)
    checks = conflict_check.check_pairs(A_std, B_std, a_pos_arr, b_pos_arr,
                                        release=release, scope="claim")
    for (a_pos, b_pos, b_id), c in zip(
            pair[["a_pos", "b_pos", "b_id"]].itertuples(index=False, name=None), checks):
        if c.ok:
            out.append({"a_pos": int(a_pos), "b_pos": int(b_pos),
                        "b_id": b_id, "released": c.released})
            a_mask[int(a_pos)] = True
            b_mask[int(b_pos)] = True
    return ClaimResult(pd.DataFrame(out), a_mask, b_mask)
