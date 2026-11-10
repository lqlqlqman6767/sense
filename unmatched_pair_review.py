# -*- coding: utf-8 -*-
"""鏈尮閰?A/B锛氬悓闄㈡牎+鐪佷唤+涓撲笟锛屾寜鍏卞悓澶囨敞瀛楃涓插仛涓€涓€閰嶅瀹℃煡銆?""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd

import normalizer as nz

BASE = Path(__file__).resolve().parent
OUT = BASE / "output"
SOURCE = OUT / "鍖归厤缁撴灉_瀹氬悜鏍囩娴嬭瘯.xlsx"

GENERIC = {
    "鏅€氱被", "鏈", "涓撶", "鍏姙", "姘戝姙", "鏅€氭壒", "鏈鎵?, "鎻愬墠鎵?,
    "鏅€氭湰绉戞壒", "鏈鏅€氭壒", "鐗╃悊", "鍘嗗彶", "缁煎悎", "涓嶉檺", "鐢?, "濂?,
    "鍙嫑鐢风敓", "鍙嫑濂崇敓", "鑹茬洸", "鑹插急", "鍙ｈ瘯", "璇", "瀛﹁垂", "浣忓",
    "鏍℃湰閮?, "涓绘牎鍖?, "鏍″尯", "鎷涚敓", "涓撲笟", "璁″垝", "瑕佹眰", "鍩瑰吇",
    "閫氳繃", "鍙傚姞", "鑰冭瘯", "褰曞彇", "鑰冪敓", "涓嶄簣", "涓嶄簣褰曞彇", "闇€鍙傚姞",
    "瀹氬悜", "闈㈠悜", "鍦板尯",
}
BAD = re.compile(r"(鍏億瀛﹁垂|浣忓|鑹茬洸|鑹插急|瑙嗗姏|韬珮|浣撻噸|闈㈣瘯|鏀垮|璇|鍙ｈ瘯|閫夌瑕佹眰|璁″垝浜烘暟|褰曞彇浜烘暟|鏈€浣庡垎|浣嶆|鎺у埗绾?")


def text(v):
    return nz.norm_text(v) or ""


def tokens(raw):
    s = text(raw)
    if not s:
        return []
    s = re.sub(r"[()锛堬級\[\]銆愩€慮", "|", s)
    out = []
    for part in re.split(r"[|,锛屻€?锛?]+", s):
        p = part.strip()
        p = re.sub(r"^(?:閫夌瑕佹眰|璇|鍙ｈ瘯|鍔炲鍦扮偣|鏍″尯|瀛﹁垂|璁″垝浜烘暟|鎷涚敓绫诲瀷)[:锛歖?", "", p)
        p = p.strip(" :锛?)
        if not (2 <= len(p) <= 80):
            continue
        if p in GENERIC or BAD.search(p):
            continue
        out.append(p)
    return list(dict.fromkeys(out))


def pair_group(alist, blist):
    """缁勫唴鎸夊叡鍚屽瓧绗︿覆鎬婚暱搴︿竴涓€閰嶅锛孊 涓嶉噸澶嶃€?""
    candidates = []
    for ai, ar, at in alist:
        aset = set(at)
        if not aset:
            continue
        for bi, br, bt in blist:
            common = sorted(aset.intersection(bt), key=lambda x: (-len(x), x))
            if not common:
                continue
            score = sum(len(x) for x in common)
            # 瀹氬悜/鍦板尯/鐝瀷绫诲瓧绗︿覆浼樺厛
            bonus = sum(3 for x in common if re.search(r"(瀹氬悜|闈㈠悜|鍦板尯|宸瀨鍘縷甯倈鍖簗鐝瓅椤圭洰|鏂瑰悜)", x))
            candidates.append({
                "ai": ai, "bi": bi, "score": score + bonus,
                "common": common[:6],
            })
    # 楂樺垎浼樺厛锛孉/B 閮藉彧鑳藉嚭鐜颁竴娆?    used_a, used_b, pairs = set(), set(), []
    for c in sorted(candidates, key=lambda x: (-x["score"], x["ai"], x["bi"])):
        if c["ai"] in used_a or c["bi"] in used_b:
            continue
        used_a.add(c["ai"])
        used_b.add(c["bi"])
        pairs.append(c)
    return pairs


def main():
    a = pd.read_excel(SOURCE, sheet_name="ASHEET", dtype=object)
    b = pd.read_excel(SOURCE, sheet_name="BSHEET", dtype=object)
    a = a[a["match_status"].isin(["UNMATCH", "REVIEW"]) & a["涓撲笟澶囨敞"].notna()].copy()
    b = b[b["鍖归厤鐘舵€?].eq("鏈尮閰?) & b["涓撲笟澶囨敞"].notna()].copy()
    for df, scol, pcol, mcol in (
        (a, "闄㈡牎鍚嶇О", "鐢熸簮鍦?, "涓撲笟鍚嶇О"),
        (b, "闄㈡牎", "鐪佷唤", "涓撲笟鍚嶇О"),
    ):
        df["_s"] = df[scol].map(nz.norm_school)
        df["_p"] = df[pcol].map(nz.norm_province if scol == "闄㈡牎鍚嶇О" else nz.norm_province_name)
        df["_m"] = df[mcol].map(nz.split_major_name).map(lambda x: x[0] if x else None)
        df["_r"] = df["涓撲笟澶囨敞"].map(text)
        df["_t"] = df["涓撲笟澶囨敞"].map(tokens)

    ag = defaultdict(list)
    for idx, row in a.iterrows():
        ag[(row["_s"], row["_p"], row["_m"])].append((idx, row, row["_t"]))
    bg = defaultdict(list)
    for idx, row in b.iterrows():
        bg[(row["_s"], row["_p"], row["_m"])].append((idx, row, row["_t"]))

    rows = []
    kwmeta = defaultdict(lambda: {"pairs": 0, "examples": []})
    groups = 0
    for key, alist in ag.items():
        blist = bg.get(key, [])
        if not blist:
            continue
        groups += 1
        for p in pair_group(alist, blist):
            ar = a.loc[p["ai"]]
            br = b.loc[p["bi"]]
            common = p["common"]
            new_kw = [x for x in common if nz.tag_mask(x) == 0]
            for kw in new_kw:
                st = kwmeta[kw]
                st["pairs"] += 1
                if len(st["examples"]) < 2:
                    st["examples"].append((ar, br))
            rows.append({
                "A涓撲笟澶囨敞": ar["涓撲笟澶囨敞"],
                "B涓撲笟澶囨敞": br["涓撲笟澶囨敞"],
                "A缂栧彿": ar["缂栧彿"],
                "B_ID": br["b_id"],
                "A闄㈡牎": ar["闄㈡牎鍚嶇О"],
                "A鐢熸簮鍦?: ar["鐢熸簮鍦?],
                "A涓撲笟": ar["涓撲笟鍚嶇О"],
                "A鐘舵€?: ar["match_status"],
                "B闄㈡牎": br["闄㈡牎"],
                "B鐪佷唤": br["鐪佷唤"],
                "B涓撲笟": br["涓撲笟鍚嶇О"],
                "鍏卞悓瀛楃涓?: " | ".join(common),
                "寤鸿鍏抽敭璇?: " | ".join(new_kw),
                "閰嶅鍒?: p["score"],
            })

    rows.sort(key=lambda r: (-r["閰嶅鍒?], r["A缂栧彿"], r["B_ID"]))
    summary = []
    for kw, st in sorted(kwmeta.items(), key=lambda kv: (-kv[1]["pairs"], kv[0])):
        ar, br = st["examples"][0]
        summary.append({
            "鍏抽敭璇?: kw, "鍊欓€夐厤瀵规暟": st["pairs"],
            "绀轰緥A": f"{ar['闄㈡牎鍚嶇О']} / {ar['涓撲笟鍚嶇О']} / {ar['涓撲笟澶囨敞']}",
            "绀轰緥B": f"{br['闄㈡牎']} / {br['涓撲笟鍚嶇О']} / {br['涓撲笟澶囨敞']}",
        })

    stem = "鏈尮閰峗鍚屼笓涓氬叡鍚屽娉╛閰嶅"
    with (OUT / f"{stem}.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["A涓撲笟澶囨敞", "B涓撲笟澶囨敞"])
        w.writeheader(); w.writerows(rows)
    with (OUT / f"{stem}_鍏抽敭璇?csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0]) if summary else ["鍏抽敭璇?])
        w.writeheader(); w.writerows(summary)

    # 鐢ㄦ埛瑕佹眰涓ゅ垪锛欰涓撲笟澶囨敞 / B涓撲笟澶囨敞锛涘悓鏃朵繚鐣欑紪鍙蜂究浜庢牳鏌?    if rows:
        pair_df = pd.DataFrame(rows)
        pair_df.to_excel(OUT / f"{stem}.xlsx", index=False)
    print(f"A={len(a)} B={len(b)} groups={groups} pairs={len(rows)} keywords={len(summary)}")
    for r in summary[:40]:
        print(r["鍊欓€夐厤瀵规暟"], r["鍏抽敭璇?])


if __name__ == "__main__":
    main()

