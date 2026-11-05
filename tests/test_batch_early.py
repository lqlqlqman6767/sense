# -*- coding: utf-8 -*-
import normalizer as nz

from tests.factories import make_b_table, make_a_batch_table


def test_b_early_three_states():
    assert nz.b_early_flag("河北", "本科提前批") == "是"
    assert nz.b_early_flag("河北", "本科批") is None
    assert nz.b_early_flag("河北", "普通批") == "否"
    assert nz.b_early_flag("河北", None) is None


def test_b_chain_replaces_only_early():
    old = nz._batch_chain_core("河北", "本科批", None)
    new = nz.b_batch_chain("河北", "本科批", None)
    assert new[3] is None
    assert new[:3] == old[:3]
    assert new[4:] == old[4:]
