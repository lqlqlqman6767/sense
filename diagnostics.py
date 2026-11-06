# -*- coding: utf-8 -*-
"""阶段 3 诊断：关键词组硬/弱冲突 CSV。"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class DiagnosticsCollector:
    rows: list = field(default_factory=list)

    def add_edges(self, a_pos, b_id, group_hard, group_weak, plan_conflict=None, plan_texts=None):
        for i, ap in enumerate(a_pos):
            hard = group_hard[i] if group_hard is not None else None
            weak = group_weak[i] if group_weak is not None else None
            for cat, items in (("硬冲突", hard), ("弱冲突", weak)):
                for item in (items or ()):
                    gname, a_text, b_text = item[:3]
                    self.rows.append({
                        "编号": ap,
                        "B_ID": b_id[i],
                        "组名": gname,
                        "A侧组集合": a_text,
                        "B侧组集合": b_text,
                        "类别": cat,
                    })

    def export_all(self, out_dir, suffix=""):
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"关键词组冲突{suffix}.csv"
        cols = ["编号", "B_ID", "组名", "A侧组集合", "B侧组集合", "类别"]
        rows = sorted(self.rows, key=lambda r: (r["编号"], str(r["B_ID"]), r["组名"]))
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        return path
