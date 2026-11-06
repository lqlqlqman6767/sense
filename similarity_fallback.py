# -*- coding: utf-8 -*-
"""R704 相似度兜底（默认关闭）。"""
from __future__ import annotations


def run_fallback(A_std, B_std, final, threshold=None, gap=None, guard=None):
    """返回 (final, 新增配对数)。

    默认关闭；阈值/差距未确认前不得启用。
    """
    if not getattr(__import__("config"), "SIMILARITY_FALLBACK_ENABLED", False):
        return final, 0
    if threshold is None or gap is None:
        return final, 0
    raise NotImplementedError("R704 相似度算法待阈值确认后实现")
