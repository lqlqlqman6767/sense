# -*- coding: utf-8 -*-
"""从最新未匹配数据中补充定向地区标签到测试表。"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "output" / "匹配结果.xlsx"
TEST = BASE / "remark_tags_test.json"

GENERIC = {
    "面向地方公安机关入警就业", "面向铁路公安机关入警就业",
    "面向移民机构入警就业", "面向移民管理机构入警就业",
}

CLASS_WORDS = [
    "云谷", "职务犯罪法律实务班", "与法国中央电子学院合作", "华光班",
    "国际传播", "在山东化工职业学院就读", "检验医师培养试验班",
    "高职技师合作培养", "乳品工艺", "国际创新课程ICC项目",
    "宠物医疗与美容技术", "新医科班", "沙产业方向", "草业工程方向",
    "药品生产与营销", "郑汝骊试验班", "陆家羲试验班",
    "与韩国建国大学合作", "中外高水平大学学生交流计划",
    "北部湾航空公司和华夏航空公司送培", "医学动物实验",
    "山东航空公司和中国邮政航空公司送培",
]


def main():
    a = pd.read_excel(SOURCE, sheet_name="ASHEET", dtype=object)
    b = pd.read_excel(SOURCE, sheet_name="BSHEET", dtype=object)
    a = a[a["match_status"].isin(["UNMATCH", "REVIEW"])]["专业备注"].dropna().astype(str)
    b = b[b["匹配状态"].eq("未匹配")]["专业备注"].dropna().astype(str)

    counts = Counter()
    patterns = (
        r"定向到[^)）;,，。]{2,30}就业",
        r"面向[^)）;,，。]{2,30}(?:招生|就业)",
        r"为[^)）;,，。]{2,30}定向培养",
    )
    for s in list(a) + list(b):
        for pat in patterns:
            for m in re.finditer(pat, s):
                value = m.group(0)
                if value in GENERIC:
                    continue
                counts[value] += 1

    data = json.loads(TEST.read_text(encoding="utf-8"))
    tags = data["tags"]
    existing = {str(w) for vals in tags.values() for w in vals}
    added = []
    for word in sorted(counts, key=lambda x: (-counts[x], x)):
        if word not in tags and word not in existing:
            tags[word] = [word]
            added.append(word)
    for word in CLASS_WORDS:
        if word not in tags and word not in existing:
            tags[word] = [word]
            added.append(word)
    TEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("counts", len(counts), "added", len(added), "tags", len(tags))
    print(" ".join(added[:100]))


if __name__ == "__main__":
    main()
