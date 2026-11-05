# -*- coding: utf-8 -*-
"""对真实计划词典做加载与基本检查（不读取 A/B 数据）。"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import plan_tags  # noqa: E402


def main():
    d = plan_tags.load_plan_tag_dict()
    print(f"tags={len(d.tag_names)} aliases={len(d.alias_table)} provinces={len(d.provinces)}")
    assert len(d.tag_names) <= 62
    for p, items in d.aliases.items():
        for a in items:
            assert a.text and a.parts, (p, a)
    print("CHECK OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
