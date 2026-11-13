# -*- coding: utf-8 -*-
"""Requirement 18.3 新增配置项启动校验的测试。"""
import pytest

import config
from errors import ConfigError


def test_default_config_passes():
    config.validate_config()


@pytest.mark.parametrize("name,value", [
    ("SIMILARITY_THRESHOLD", 1.5),
    ("SIMILARITY_GAP", -0.1),
    ("SIMILARITY_GAP", True),
    ("PROF_SEPARATOR", " ;"),
    ("PROF_SEPARATOR", ""),
    ("U04_B_ID_LIMIT", True),
    ("U04_B_ID_LIMIT", 0),
    ("U04_B_ID_LIMIT", 2.5),
    ("CLAIM_MODE", "yes"),
    ("A_BATCH_PARTICIPATES_AS_REMARK", 1),
    ("A_BATCH_LEGAL", {"普通类", "提前批", "其他"}),
    ("B_BATCH_MAP", {"不存在": "普通类"}),
])
def test_invalid_values_raise(monkeypatch, name, value):
    monkeypatch.setattr(config, name, value)
    with pytest.raises(ConfigError):
        config.validate_config()


def test_similarity_gap_zero_is_valid(monkeypatch):
    monkeypatch.setattr(config, "SIMILARITY_GAP", 0)
    config.validate_config()


def test_similarity_disabled_skips_threshold_check(monkeypatch):
    monkeypatch.setattr(config, "SIMILARITY_FALLBACK_ENABLED", False)
    monkeypatch.setattr(config, "SIMILARITY_THRESHOLD", None)
    monkeypatch.setattr(config, "SIMILARITY_GAP", None)
    config.validate_config()


def test_rule_table_must_contain_new_rules(monkeypatch):
    rules = [r for r in config.RULE_TABLE if r[0] != "R704"]
    monkeypatch.setattr(config, "RULE_TABLE", rules)
    with pytest.raises(ConfigError):
        config.validate_config()


def test_missing_new_risk_tag_fails(monkeypatch):
    tags = tuple(t for t in config.RISK_TAGS if t != config.RISK_PROF_EMPTY)
    monkeypatch.setattr(config, "RISK_TAGS", tags)
    with pytest.raises(ConfigError):
        config.validate_config()
