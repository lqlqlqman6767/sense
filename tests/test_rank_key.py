# -*- coding: utf-8 -*-
import numpy as np
import pytest

import resolver


def test_compose_rank_field_order_and_width():
    out = resolver.compose_rank(
        early_pref=[1, 0],
        P=[1, 4095],
        plan_score=[2, 0],
        key_code=[1, 191],
        gender_match=[1, 0],
        weak_free=[0, 1],
    )
    assert out[0] > out[1]
    assert out.dtype == np.int64


def test_plan_score_orders_above_key_code():
    vals = resolver.compose_rank(
        early_pref=[0, 0],
        P=[100, 100],
        plan_score=[2, 1],
        key_code=[1, 191],
        gender_match=[0, 0],
        weak_free=[1, 1],
    )
    assert vals[0] > vals[1]


def test_constant_new_fields_keep_legacy_order():
    P = np.array([10, 10, 11], dtype=np.int64)
    key = np.array([1, 191, 1], dtype=np.int64)
    new = resolver.compose_rank(
        early_pref=np.zeros(3),
        P=P,
        plan_score=np.ones(3),
        key_code=key,
        gender_match=np.zeros(3),
        weak_free=np.ones(3),
    )
    legacy = P * 4096 + key
    order_new = np.argsort(-new)
    order_legacy = np.argsort(-legacy)
    assert order_new.tolist() == order_legacy.tolist()


def test_compose_rank_rejects_out_of_range():
    with pytest.raises(AssertionError):
        resolver.compose_rank(
            early_pref=[2], P=[1], plan_score=[0], key_code=[0],
            gender_match=[0], weak_free=[1],
        )
