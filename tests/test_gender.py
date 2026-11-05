# -*- coding: utf-8 -*-
import normalizer as nz


def test_norm_gender_a():
    assert nz.norm_gender_a("1") == ("男", False)
    assert nz.norm_gender_a("4.0") == ("原则上女", False)
    assert nz.norm_gender_a(None) == ("不限", False)
    assert nz.norm_gender_a("未知值") == ("不限", True)


def test_norm_gender_b_and_tags():
    assert nz.norm_gender_b("男") == "男"
    assert nz.norm_gender_b("男女") == "未知"
    assert nz.norm_gender_b("不限") == "不限"
    assert nz.norm_gender_b(None) is None
    ex = nz.get_tag_extras()
    assert nz.gender_from_tags(ex.male_mask, ex) == "男"
    assert nz.gender_from_tags(ex.female_mask, ex) == "女"
    assert nz.gender_from_tags(0, ex) is None
