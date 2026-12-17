# -*- coding: utf-8 -*-
"""关键词词典新增词条及长短同义词掩码一致性回归测试。"""
import pytest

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


@pytest.mark.parametrize("short_w,long_w", [
    ("面向厦门", "面向厦门生源招生"),
    ("面向漳州", "面向漳州生源招生"),
    ("面向泉州", "面向泉州生源招生"),
    ("面向福州", "面向福州生源招生"),
    ("面向莆田", "面向莆田生源招生"),
    ("面向宁德", "面向宁德生源招生"),
    ("面向南平", "面向南平生源招生"),
    ("面向三明", "面向三明生源招生"),
    ("面向平潭", "面向平潭生源招生"),
    ("面向龙岩", "面向龙岩生源招生"),
    ("面向青岛", "面向青岛地区招生"),
    ("面向青岛市", "面向青岛地区招生"),
    ("面向武汉", "面向武汉市"),
    ("南疆单列", "南疆单列计划"),
    ("对口援疆", "对口援疆计划"),
])
def test_mianxiang_short_and_long_variants_share_identical_mask(short_w, long_w):
    m_short = nz.tag_mask(short_w)
    m_long = nz.tag_mask(long_w)
    assert m_short != 0
    assert m_short == m_long


def test_police_destination_keywords_and_typo_compatibility():
    # 地方公安 4 种长短/历史错字写法必须生成完全相同的非零掩码
    local_variants = (
        "面向地方公安机关就业",
        "面向地方公安机关入警就业",
        "面向地方公安机关入警",
        "面向地方公安机关人警就业",
    )
    masks = [nz.tag_mask(w) for w in local_variants]
    assert masks[0] != 0
    assert len(set(masks)) == 1

    # 其余 5 类专门公安机关长短写法一致且彼此区分
    other_pairs = [
        ("面向铁路公安机关入警", "面向铁路公安机关入警就业"),
        ("面向移民机构入警", "面向移民管理机构入警就业"),
        ("面向海关缉私部门入警", "面向海关缉私部门入警就业"),
        ("面向首都机场公安机关入警", "面向首都机场公安机关入警就业"),
        ("面向新疆生产建设兵团公安机关入警", "面向新疆生产建设兵团公安机关入警就业"),
    ]
    distinct_masks = {masks[0]}
    for w1, w2 in other_pairs:
        m1, m2 = nz.tag_mask(w1), nz.tag_mask(w2)
        assert m1 != 0 and m1 == m2
        distinct_masks.add(m1)
    assert len(distinct_masks) == 6


def test_tibet_directional_and_regional_tags():
    # 定向西藏同时置位“定向”父标签与“定向西藏”子标签，且支持“非西藏生源定向西藏就业”及否定前缀
    for txt in ("定向西藏", "定向西藏就业", "定向:西藏就业", "定向：西藏就业", "非西藏生源定向西藏就业"):
        tags = set(nz.mask_to_tags(nz.tag_mask(nz.norm_text(txt))))
        assert {"定向", "定向西藏"} <= tags
    assert nz.tag_mask("非定向") == 0
    assert nz.tag_mask("非定向西藏") == 0

    # 山东地市与湖南县市新增词条识别正常
    assert nz.mask_to_tags(nz.tag_mask("省属公费师范生,面向淄博市就业")) == ["公费师范", "面向淄博市"]
    assert nz.mask_to_tags(nz.tag_mask("(面向石门县)")) == ["面向石门县"]
    assert nz.mask_to_tags(nz.tag_mask("(面向祁阳市)")) == ["面向祁阳市"]

    # 已识别有副作用的甘肃 5 词确保未混入词表
    for excluded in ("面向临夏州", "面向甘南州", "面向积石山县", "面向天祝", "面向五县"):
        assert excluded not in config.REMARK_TAGS
        assert nz.tag_mask(excluded) == 0

