# -*- coding: utf-8 -*-
"""v3 排序位宽与优先级（第 5 点）测试。"""
import numpy as np
import pytest

import resolver


def _rank(**kw):
    base = {"layer": 0, "subject": 0, "group": 0, "code": 0, "batch": 0,
            "prof_pref": 0, "gender": 0, "keyword": 0, "soft": 0, "weak_free": 1}
    base.update(kw)
    return int(resolver.compose_rank(**{k: [v] for k, v in base.items()})[0])


def test_priority_order_v3():
    # 依次比较：层次 > 科类 > 专业组 > 专业代码 > 批次 > 专业性质 > 性别 > 关键字 > 软证据
    assert _rank(layer=1) > _rank(layer=0, subject=1, group=1, code=1, batch=1,
                                  prof_pref=2, gender=1, keyword=1023, soft=2047)
    assert _rank(subject=1) > _rank(subject=0, group=1, code=1, batch=1,
                                    prof_pref=2, gender=1, keyword=1023, soft=2047)
    assert _rank(group=1) > _rank(group=0, code=1, batch=1, prof_pref=2,
                                  gender=1, keyword=1023, soft=2047)
    assert _rank(code=1) > _rank(code=0, batch=1, prof_pref=2, gender=1,
                                 keyword=1023, soft=2047)
    assert _rank(batch=1) > _rank(batch=0, prof_pref=2, gender=1,
                                  keyword=1023, soft=2047)
    assert _rank(prof_pref=2) > _rank(prof_pref=0, gender=1, keyword=1023, soft=2047)
    assert _rank(gender=1) > _rank(gender=0, keyword=1023, soft=2047)
    assert _rank(keyword=100) > _rank(keyword=0, soft=2047)
    assert _rank(soft=100) > _rank(soft=0)
    assert _rank(weak_free=1) > _rank(weak_free=0)


def test_prof_pref_beats_keyword():
    # 专业性质更优但关键字更差 vs 相反：前者胜出
    better_prof = _rank(prof_pref=2, keyword=0)
    better_keyword = _rank(prof_pref=0, keyword=1023)
    assert better_prof > better_keyword


def test_compose_rank_rejects_out_of_range():
    with pytest.raises(AssertionError):
        resolver.compose_rank(layer=[2], subject=[0], group=[0], code=[0], batch=[0],
                              prof_pref=[0], gender=[0], keyword=[0], soft=[0],
                              weak_free=[1])
