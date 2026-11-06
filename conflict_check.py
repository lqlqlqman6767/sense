# -*- coding: utf-8 -*-
"""阶段 4 共用冲突检查（R703 等复用）。"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

import resolver

RELEASE_CLASSES = ("计划标签", "备注关键词标签", "关键词组", "专业组代码", "专业代码")
RELEASE_KEY_TO_CLASS = {
    "plan_tag": "计划标签", "remark_tag": "备注关键词标签", "keyword_group": "关键词组",
    "major_group": "专业组代码", "major_code": "专业代码",
}


def release_class_of(name):
    if name == "plan_tag":
        return "计划标签"
    if name in ("remark", "major_tag"):
        return "备注关键词标签"
    if name.startswith("关键词组/"):
        return "关键词组"
    if name in ("major_group", "code"):
        return "专业组代码" if name == "major_group" else "专业代码"
    return None


@dataclass(frozen=True)
class PairConflicts:
    unreleased: tuple
    released: tuple

    @property
    def ok(self):
        return not self.unreleased


def check_pairs(A_std, B_std, a_pos, b_pos, release=frozenset(), scope="standard"):
    st = resolver.compare_edges(A_std, B_std, np.asarray(a_pos), np.asarray(b_pos))
    out = []
    for i in range(len(a_pos)):
        names = list(st["conflicts"][i] or ())
        names += [f"弱冲突:{cat}" for cat, *_ in (st["weak_items"][i] or ())]
        if scope == "claim":
            if st["major_group"][i] == resolver.CONFLICT:
                names.append("major_group")
            if st["code"][i] == resolver.CONFLICT:
                names.append("code")
            if st["major_tag"][i] != resolver.MATCH:
                names.append("major_tag")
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
