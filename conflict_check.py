# -*- coding: utf-8 -*-
"""阶段 4 共用冲突检查（R703 等复用）。"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

import hard_rules as hr
import resolver

RELEASE_CLASSES = ("备注关键词标签",)  # v3：release 只能放行非硬证据，硬冲突不可放行
RELEASE_KEY_TO_CLASS = {
    "plan_tag": "计划标签", "remark_tag": "备注关键词标签", "keyword_group": "关键词组",
    "major_group": "专业组代码", "major_code": "专业代码",
}


def release_class_of(name):
    # v3 F06：仅“备注关键词标签”属非硬证据可放行；
    # 科类/专业组/批次/专业标签/性别/关键词组等硬冲突一律不可通过 release 跳过。
    if name in ("remark", "major_tag"):
        return "备注关键词标签"
    return None


@dataclass(frozen=True)
class PairConflicts:
    unreleased: tuple
    released: tuple

    @property
    def ok(self):
        return not self.unreleased


def _hard_rule_names(A_std, B_std, a_pos, b_pos, scope):
    """批次性质/专业标签硬规则。

    保留 scope 参数以兼容历史调用签名（当前业务口径下“专业标签单侧为空”
    由 hr.prof_category 统一放行并最终记 R705，不再按 scope 区分）。
    返回每个配对一个字符串（多个字段用 | 连接，无冲突为空串），与输入等长。
    """
    if "prof_set" not in A_std.columns or "prof_set" not in B_std.columns:
        return ["" for _ in a_pos]
    a_idx = np.asarray(a_pos, dtype=np.int64)
    b_idx = np.asarray(b_pos, dtype=np.int64)
    a_prof = A_std["prof_set"].to_numpy(dtype=object)[a_idx]
    b_prof = B_std["prof_set"].to_numpy(dtype=object)[b_idx]
    a_bn = (A_std["batch_nature"].to_numpy(dtype=object)[a_idx]
            if "batch_nature" in A_std.columns else None)
    b_bn = (B_std["batch_nature"].to_numpy(dtype=object)[b_idx]
            if "batch_nature" in B_std.columns else None)
    out = []
    for i in range(len(a_idx)):
        names = []
        cat = hr.prof_category(a_prof[i], b_prof[i])
        if cat == "eliminate":
            names.append("专业标签")
        if a_bn is not None and b_bn is not None and hr.batch_conflict(a_bn[i], b_bn[i]):
            names.append("批次性质")
        out.append("|".join(names))
    return out


def check_pairs(A_std, B_std, a_pos, b_pos, release=frozenset(), scope="standard"):
    a_arr = np.asarray(a_pos, dtype=np.int64)
    b_arr = np.asarray(b_pos, dtype=np.int64)
    st = resolver.compare_edges(A_std, B_std, a_arr, b_arr)
    hard = _hard_rule_names(A_std, B_std, a_arr, b_arr, scope)
    has_collect = "collect" in A_std.columns and "collect" in B_std.columns
    if has_collect:
        a_col = A_std["collect"].to_numpy(dtype=bool)[a_arr]
        b_col = B_std["collect"].to_numpy(dtype=bool)[b_arr]
    out = []
    for i in range(len(a_arr)):
        names = list(st["conflicts"][i] or ())
        names += [f"弱冲突:{cat}" for cat, *_ in (st["weak_items"][i] or ())]
        if i < len(hard) and hard[i]:
            names.extend(hard[i].split("|"))
        if has_collect and bool(a_col[i]) != bool(b_col[i]):
            names.append("是否征集")
        unreleased, released = [], set()
        for n in dict.fromkeys(names):
            cls = release_class_of(n)
            if cls in release:
                released.add(cls)
            else:
                unreleased.append(n)
        out.append(PairConflicts(tuple(unreleased),
                                 tuple(c for c in RELEASE_CLASSES if c in released)))
    return out


def check_pair(A_std, B_std, a_pos, b_pos, release=frozenset(), scope="standard"):
    return check_pairs(A_std, B_std, [a_pos], [b_pos], release, scope)[0]


def default_guard(stage, A_std, B_std, a_pos, b_pos):
    return check_pair(A_std, B_std, a_pos, b_pos).ok
