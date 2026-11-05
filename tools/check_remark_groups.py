# -*- coding: utf-8 -*-
"""核对阶段 3 的 remark_tags.json 三个关键词组。"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import config  # noqa: E402


def main():
    d = config.REMARK_EXTRAS_RAW
    groups = d.get("groups", {})
    assert set(groups) == {"协同模式", "合作学校", "教师专项定向地区"}, groups.keys()
    assert {"2+2", "4+0"} <= set(groups["协同模式"])
    assert "与江门职业技术学院协同培养" in groups["合作学校"]
    assert set(groups["教师专项定向地区"]) >= {"惠来", "潮阳", "揭西", "南澳", "始兴", "南雄"}
    assert d.get("generic") == ["5+3"]
    assert d.get("gender") == {"male": ["男"], "female": ["女"]}
    print("groups OK:", {k: len(v) for k, v in groups.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
