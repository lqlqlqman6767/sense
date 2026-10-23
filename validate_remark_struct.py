# -*- coding: utf-8 -*-
"""结构化备注解析/比较的最小校验。"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from remark_parser import parse_remark
from remark_compare import compare_remark_struct


def check(name, cond):
    if not cond:
        raise AssertionError(name)
    print(f"OK  {name}")


def main():
    p1 = parse_remark("省属公费农科生，面向德州市就业")
    p2 = parse_remark("公费农科生，面向滨州就业")
    check("project 归并", p1["project"] == p2["project"] == "公费农科生")
    check("城市归一化", p1["employment_city"] == "德州市" and p2["employment_city"] == "滨州市")
    r = compare_remark_struct(p1, p2)
    check("城市冲突为硬冲突", r["hard"] and "employment_city" in r["conflicting"])

    d1 = parse_remark("5+3一体化,儿科学方向")
    d2 = parse_remark("5+3一体化")
    check("方向解析", d1["training_direction"] == "儿科学方向")
    check("缺方向不冲突", not compare_remark_struct(d1, d2)["hard"])

    l1 = parse_remark("(包含专业:人工智能(数智实验班)、人工智能、数据科学与大数据技术。)")
    l2 = parse_remark("人工智能(数智实验班)、人工智能、数据科学与大数据技术")
    check("专业清单一致", l1["professional_list"] == l2["professional_list"])
    check("清单一致不是硬冲突", not compare_remark_struct(l1, l2)["hard"])

    e1 = parse_remark("(色盲、色弱不录,预科办学点)(临床医学、口腔医学、眼视光医学、医学影像学、儿科学)")
    e2 = parse_remark("临床医学、口腔医学、眼视光医学、医学影像学、儿科学")
    check("限制条件与清单拆分", "色盲" in e1["admission_restrictions"] and len(e1["professional_list"]) == 5)
    check("清单一致", not compare_remark_struct(e1, e2)["hard"])

    i1 = parse_remark("国际本科学术互认课程")
    i2 = parse_remark("ISEC")
    check("ISEC 同义项目", i1["project"] == i2["project"] == "国际本科学术互认课程")

    n1 = parse_remark("未来卓越教师实验班、非师范")
    n2 = parse_remark("未来卓越教师实验班、非公费师范")
    check("非师范/非公费师范不合并", n1["project"] == n2["project"] == "实验班")

    print("REMARK STRUCT VALIDATION OK")


if __name__ == "__main__":
    main()
