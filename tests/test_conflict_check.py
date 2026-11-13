# -*- coding: utf-8 -*-
import conflict_check as cc


def test_release_class_mapping():
    assert cc.release_class_of("remark") == "备注关键词标签"
    assert cc.release_class_of("major_tag") == "备注关键词标签"
    # v3：硬冲突不可通过 release 放行
    assert cc.release_class_of("plan_tag") is None
    assert cc.release_class_of("关键词组/合作学校") is None
    assert cc.release_class_of("major_group") is None
    assert cc.release_class_of("code") is None
    assert cc.release_class_of("batch") is None


def test_pair_conflicts_ok():
    assert cc.PairConflicts((), ("计划标签",)).ok
    assert not cc.PairConflicts(("plan_tag",), ()).ok
