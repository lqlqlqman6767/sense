# -*- coding: utf-8 -*-
"""R704 相似度兜底（默认关闭）。"""
from __future__ import annotations

from difflib import SequenceMatcher


def _text(v):
    return "" if v is None else str(v)


def score_pair(a, b):
    """返回 0–1 的备注/批次相似度，不使用专业名称，仅用于回测。"""
    ar = _text(a.get("remark_major_core")) or _text(a.get("batch_name"))
    br = _text(b.get("remark_major_core")) or _text(b.get("batch_name"))
    if not ar or not br:
        return 0.0
    return round(SequenceMatcher(None, ar, br).ratio(), 6)


def run_fallback(A_std, B_std, final, threshold=None, gap=None, guard=None):
    """返回 (final, 新增配对数)。默认关闭；阈值/差距未确认前不得启用。"""
    import config
    if not getattr(config, "SIMILARITY_FALLBACK_ENABLED", False):
        return final, 0
    if threshold is None or gap is None:
        return final, 0
    raise NotImplementedError("R704 相似度算法待阈值确认后实现")
