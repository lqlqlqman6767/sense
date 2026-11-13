# -*- coding: utf-8 -*-
"""t27：config 顶部路径唯一 + main 无参数尊重 config。"""
import ast
from pathlib import Path

import config
import main as app


def _config_assign_counts():
    src = (Path(__file__).resolve().parents[1] / "config.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    names = {"INPUT_A", "INPUT_B", "OUTPUT", "KEYWORD_REPORT"}
    counts = {n: 0 for n in names}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in names:
                    counts[target.id] += 1
    return counts


def test_config_paths_defined_once_at_top():
    assert _config_assign_counts() == {
        "INPUT_A": 1, "INPUT_B": 1, "OUTPUT": 1, "KEYWORD_REPORT": 1}


def test_no_args_uses_config_output_and_keyword(tmp_path):
    paths = app.resolve_run_paths(app.parse_args([]))
    assert Path(paths.output) == Path(config.OUTPUT)
    assert Path(paths.keyword_report) == Path(config.KEYWORD_REPORT)


def test_explicit_output_wins_and_no_global_pollution(tmp_path):
    before_out, before_kw = config.OUTPUT, config.KEYWORD_REPORT
    out = tmp_path / "自定义结果.xlsx"
    paths = app.resolve_run_paths(app.parse_args(["--output", str(out)]))
    assert Path(paths.output) == out
    assert Path(paths.keyword_report).parent == tmp_path
    assert config.OUTPUT == before_out and config.KEYWORD_REPORT == before_kw


def test_main_prints_resolved_paths_before_reading(tmp_path, monkeypatch, capsys):
    a = tmp_path / "a.xlsx"; b = tmp_path / "b.xlsx"; out = tmp_path / "out.xlsx"
    monkeypatch.setattr(config, "INPUT_A", a)
    monkeypatch.setattr(config, "INPUT_B", b)
    monkeypatch.setattr(config, "OUTPUT", out)

    def boom(*_a, **_k):
        raise RuntimeError("stop-before-read")

    monkeypatch.setattr(app.loader, "read_table", boom)
    try:
        app.main([])
    except RuntimeError as exc:
        assert str(exc) == "stop-before-read"
    else:
        raise AssertionError("expected read stop")
    text = capsys.readouterr().out
    assert f"[路径] A 输入: {a.resolve()}" in text
    assert f"[路径] B 输入: {b.resolve()}" in text
    assert f"[路径] 输出:   {out.resolve()}" in text
