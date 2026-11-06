# -*- coding: utf-8 -*-
"""R704 相似度兜底（默认关闭）。"""
from __future__ import annotations

from difflib import SequenceMatcher


def _text(v):
    return "" if v is None else str(v)


def score_pair(a, b):
    """返回 0–1 的简单相似度，仅用于回测，不改变匹配结果。"""
    am = _text(a.get("major_name"))
    bm = _text(b.get("major_name"))
    ar = _text(a.get("remark_major_core")) or _text(a.get("batch_name"))
    br = _text(b.get("remark_major_core")) or _text(b.get("batch_name"))
    sm = SequenceMatcher(None, am, bm).ratio()
    sr = SequenceMatcher(None, ar, br).ratio()
    return round((sm + sr) / 2, 6)


def run_fallback(A_std, B_std, final, threshold=None, gap=None, guard=None):
    """返回 (final, 新增配对数)。默认关闭；阈值/差距未确认前不得启用。"""
    import config
    if not getattr(config, "SIMILARITY_FALLBACK_ENABLED", False):
        return final, 0
    if threshold is None or gap is None:
        return final, 0
    raise NotImplementedError("R704 相似度算法待阈值确认后实现")
