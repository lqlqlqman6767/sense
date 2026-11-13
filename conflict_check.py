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
    """批次性质/专业标签硬规则；弱类仅在 scope='claim'（R703/R704）放行。

    返回每个配对一个字符串（多个字段用 | 连接，无冲突为空串），与输入等长。
    """
    if "prof_set" not in A_std.columns or "prof_set" not in B_std.columns:
        return ["" for _ in a_pos]
    out = []
    for ap, bp in zip(np.asarray(a_pos), np.asarray(b_pos)):
        a = A_std.iloc[int(ap)]
        b = B_std.iloc[int(bp)]
        names = []
        cat = hr.prof_category(a["prof_set"], b["prof_set"])
        if cat == "eliminate":
            names.append("专业标签")
        if hr.batch_conflict(a.get("batch_nature"), b.get("batch_nature")):
            names.append("批次性质")
        out.append("|".join(names))
    return out


def check_pairs(A_std, B_std, a_pos, b_pos, release=frozenset(), scope="standard"):
    st = resolver.compare_edges(A_std, B_std, np.asarray(a_pos), np.asarray(b_pos))
    hard = _hard_rule_names(A_std, B_std, a_pos, b_pos, scope)
    out = []
    for i in range(len(a_pos)):
        names = list(st["conflicts"][i] or ())
        names += [f"弱冲突:{cat}" for cat, *_ in (st["weak_items"][i] or ())]
        if i < len(hard) and hard[i]:
            names.extend(hard[i].split("|"))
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
