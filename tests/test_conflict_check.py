# -*- coding: utf-8 -*-
import conflict_check as cc


def test_release_class_mapping():
    assert cc.release_class_of("plan_tag") == "计划标签"
    assert cc.release_class_of("remark") == "备注关键词标签"
    assert cc.release_class_of("关键词组/合作学校") == "关键词组"
    assert cc.release_class_of("major_group") == "专业组代码"
    assert cc.release_class_of("code") == "专业代码"
    assert cc.release_class_of("batch") is None


def test_pair_conflicts_ok():
    assert cc.PairConflicts((), ("计划标签",)).ok
    assert not cc.PairConflicts(("plan_tag",), ()).ok
