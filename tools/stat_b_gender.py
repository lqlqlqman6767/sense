# -*- coding: utf-8 -*-
"""阶段 3 只读调查：统计 B 表招生性别取值。"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import config  # noqa: E402


def main():
    B = pd.read_excel(config.INPUT_B, dtype=object)
    if "招生性别" not in B.columns:
        print("B 表没有招生性别列")
        return 0
    print(B["招生性别"].value_counts(dropna=False).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
