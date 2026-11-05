# -*- coding: utf-8 -*-
import ast
from pathlib import Path

FILES = (
    "normalizer.py", "resolver.py", "remark_compare.py", "global_check.py",
    "review_fallback.py", "review_second.py", "last_pair.py", "unique_claim.py",
    "similarity_fallback.py", "conflict_check.py",
)
BAD = {"plan_type_text", "_plan_type", "plan_type"}


def test_no_plan_type_in_matching_files():
    root = Path(__file__).resolve().parent.parent
    found = []
    for name in FILES:
        p = root / name
        if not p.exists():
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        docs = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
                doc = ast.get_docstring(node)
                if doc:
                    docs.add(doc)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in BAD:
                found.append(f"{name}: Name {node.id}")
            elif isinstance(node, ast.Attribute) and node.attr in BAD:
                found.append(f"{name}: Attribute {node.attr}")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value in docs:
                    continue
                if node.value in BAD:
                    found.append(f"{name}: Constant {node.value}")
    assert not found, found
