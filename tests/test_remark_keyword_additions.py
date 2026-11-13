# -*- coding: utf-8 -*-
"""关键词词典新增“融创班/实验班”的最小回归。"""
import config
import normalizer as nz


def test_new_keywords_are_recognized():
    assert "融创班" in config.REMARK_TAGS
    assert "实验班" in config.REMARK_TAGS
    assert nz.mask_to_tags(nz.tag_mask("融创班")) == ["融创班"]
    assert nz.mask_to_tags(nz.tag_mask("实验班")) == ["实验班"]


def test_new_keywords_do_not_break_negation_or_longer_tags():
    assert nz.mask_to_tags(nz.tag_mask("非实验班")) == []
    # 更长既有标签仍优先命中自身，不被泛化“实验班”覆盖
    assert "创新实验班" in nz.mask_to_tags(nz.tag_mask("创新实验班"))
