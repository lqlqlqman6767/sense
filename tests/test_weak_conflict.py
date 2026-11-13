# -*- coding: utf-8 -*-
import normalizer as nz
import resolver


def _tag(name):
    return 1 << list(nz.config.REMARK_TAGS).index(name)


def _base(**kw):
    r = {"school_id": "1001", "province": "河北", "major_name": "计算机",
         "major_base": "计算机", "layer": "本科", "subject": "物理类",
         "major_group": None, "code": None, "plan_mask": 0,
         "major_name_mask": 0, "gender": None}
    r.update(kw)
    return r


def test_group_one_to_many_hard():
    # v3 F05：同组不同标签即硬互斥，一对多不再降弱。
    a = _base(remark_mask=_tag("与江门职业技术学院协同培养"))
    b = _base(b_id="B_1",
              remark_mask=_tag("与广东机电职业技术学院协同培养") |
                          _tag("与中山火炬职业技术学院协同培养"))
    r = resolver.resolve_one(a, [b])
    assert (r.status, r.reason) == ("UNMATCH", "U04")
    assert any("关键词组" in str(f) for f in (r.diagnostics.conflicts[0][1] or ()))


def test_group_one_to_one_different_hard():
    a = _base(remark_mask=_tag("与江门职业技术学院协同培养"))
    b = _base(b_id="B_1", remark_mask=_tag("与广东机电职业技术学院协同培养"))
    r = resolver.resolve_one(a, [b])
    assert (r.status, r.reason) == ("UNMATCH", "U04")
