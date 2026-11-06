# -*- coding: utf-8 -*-
"""R704 相似度回测：只读，不改正式结果。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import similarity_fallback  # noqa: E402

A_COLS = ["生源地", "科类", "院校代码", "专业名称", "专业备注", "批次", "编号"]
B_COLS = ["省份", "科类", "院校", "专业名称", "专业备注", "批次", "b_id", "匹配状态"]


def _key(a, b):
    return (str(a["院校代码"]), str(a["生源地"]), str(a["专业名称"]))


def run(path, out, thresholds):
    a = pd.read_excel(path, sheet_name="ASHEET", dtype=object).fillna("")
    b = pd.read_excel(path, sheet_name="BSHEET", dtype=object).fillna("")
    a = a[a["match_status"].isin(["UNMATCH", "REVIEW"])]
    b = b[b["匹配状态"] != "MATCH"]
    matched = set()
    for _, r in pd.read_excel(path, sheet_name="ASHEET", dtype=object).fillna("").iterrows():
        if r["match_status"] == "MATCH":
            matched.add((str(r["院校代码"]), str(r["生源地"]), str(r["专业名称"])))
    rows = []
    for _, ar in a.iterrows():
        key = _key(ar, None)
        if key in matched:
            continue
        cands = []
        for _, br in b.iterrows():
            if str(br["院校"]) != key[0] or str(br["省份"]) != key[1] or str(br["专业名称"]) != key[2]:
                continue
            sa, sb = str(ar["科类"]).strip(), str(br["科类"]).strip()
            if sa and sb and sa != sb:
                continue
            score = similarity_fallback.score_pair(
                {"remark_major_core": ar["专业备注"], "batch_name": ar["批次"]},
                {"remark_major_core": br["专业备注"], "batch_name": br["批次"]},
            )
            cands.append((score, br["b_id"], br))
        if not cands:
            continue
        cands.sort(key=lambda x: -x[0])
        for rank, (score, bid, br) in enumerate(cands, 1):
            gap = score - cands[1][0] if len(cands) > 1 else score
            for th in thresholds:
                if score < th:
                    continue
                row = {c: ar[c] for c in A_COLS}
                row.update({"score": score, "score_rank": rank, "gap": round(gap, 6),
                            "threshold": th, "B_ID": bid, "gap_ok": gap > 0.15,
                            "decision": "MATCH" if gap > 0.15 else "REVIEW"})
                rows.append(row)
    pd.DataFrame(rows).to_csv(out, index=False, encoding="utf-8-sig")
    print(f"{path} -> {out} rows={len(rows)}")


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--thresholds", default="0.5,0.6,0.7,0.8,0.9")
    args = p.parse_args(argv)
    run(args.input, args.output, [float(x) for x in args.thresholds.split(",")])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
