# -*- coding: utf-8 -*-
"""备注结构化解析。

原则：
- 原始备注永远保留；
- 只提取能确定的属性，无法确定的片段放入 unparsed_text；
- 不做模糊相似度；
- 解析结果按原始文本缓存，避免重复计算。
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

PARSE_VERSION = "remark-struct-v1"

# 项目类型：先匹配更长的写法，避免“公费师范生”被误识别成“师范生”
_PROJECT_RULES = (
    (re.compile(r"(?:省属|国家|地方)?公费农科生"), "公费农科生"),
    (re.compile(r"(?:省属|国家|地方)?公费师范生"), "公费师范生"),
    (re.compile(r"(?:省属|国家|地方)?优师(?:专项|计划)?"), "优师"),
    (re.compile(r"双学士学位(?:复合型人才培养项目)?"), "双学士学位"),
    (re.compile(r"国际本科学术互认课程(?:项目)?"), "国际本科学术互认课程"),
    (re.compile(r"本科学术互认课程(?:项目)?"), "国际本科学术互认课程"),
    (re.compile(r"\bISEC\b", re.I), "国际本科学术互认课程"),
    (re.compile(r"中外合作办学"), "中外合作"),
    (re.compile(r"(?:高职)?(?:与[^，,；;（）()]{2,30})?分段培养(?:项目)?"), "分段培养"),
    (re.compile(r"(?:与[^，,；;（）()]{2,30})?订单(?:定向)?培养"), "订单培养"),
    (re.compile(r"定向培养"), "定向培养"),
    (re.compile(r"少数民族预科班|预科班|预科"), "预科班"),
    (re.compile(r"民族班"), "民族班"),
    (re.compile(r"(?:国家|地方|高校|苏区|乡村振兴)?专项(?:计划)?"), "专项"),
    (re.compile(r"(?:拔尖|卓越|菁英|实验|基地|领军|创新|未来卓越教师)班"), "实验班"),
    (re.compile(r"基地班"), "基地班"),
)

_CITY_SUFFIXES = ("市", "县", "区", "州", "盟", "旗")
_MAJOR_HINTS = (
    "医学", "工程", "科学", "技术", "管理", "经济", "法学", "文学", "教育",
    "艺术", "农学", "理学", "会计", "金融", "计算机", "人工智能", "临床",
    "口腔", "眼视光", "影像", "儿科", "药学", "护理", "软件", "数据",
    "电子", "电气", "机械", "材料", "土木", "建筑", "化学", "生物",
    "数学", "物理", "汉语言", "英语", "新闻", "传播", "知识产权",
    "新媒体", "电子商务", "物流管理", "行政管理", "社会保障", "环境",
    "地理", "统计", "自动化", "通信", "能源", "食品", "园艺", "植物",
    "动物", "市场营销", "人力资源", "旅游管理", "酒店管理", "公共事业",
    "国际经济与贸易", "工商管理",
)
_RESTRICTION_PATTERNS = (
    ("色盲", re.compile(r"色盲")),
    ("色弱", re.compile(r"色弱")),
    ("单色识别不全", re.compile(r"单色识别不全")),
    ("只招男生", re.compile(r"只招男生|仅招男生")),
    ("只招女生", re.compile(r"只招女生|仅招女生")),
    ("身高", re.compile(r"身高")),
    ("视力", re.compile(r"视力|近视|屈光")),
    ("面试", re.compile(r"面试")),
    ("政审", re.compile(r"政审|政治考察")),
    ("外语语种", re.compile(r"外语语种|语种要求")),
)
_LANGUAGE_WORDS = ("英语", "日语", "俄语", "法语", "德语", "西班牙语", "朝鲜语", "朝语文")


def _norm(s):
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    s = s.replace("（", "(").replace("）", ")")
    s = s.replace("，", ",").replace("；", ";").replace("：", ":")
    s = re.sub(r"\s+", "", s)
    return s.strip()


def _core_text(s):
    """去掉括号/标点后的精确备注文本，用于“完全相同”决胜，不做相似度。"""
    s = _norm(s)
    s = re.sub(r"[()（）\s,，、;；:：。]", "", s)
    s = re.sub(r"^(?:包含|含)?(?:专业[:：]?)", "", s)
    return s


def core_text(raw):
    """公开的精确备注文本，用于 resolver 的“同备注”决胜。"""
    return _core_text("" if raw is None else str(raw))


def plan_type_text(raw):
    """提取互斥计划类型：国家专项/地方专项/民族班/公费师范/普通类等。"""
    s = _norm(raw)
    if not s:
        return None
    details = (
        ("国家专项", "国家专项"),
        ("地方专项", "地方专项"),
        ("高校专项", "高校专项"),
        ("苏区专项", "苏区专项"),
        ("乡村振兴专项", "乡村振兴专项"),
        ("自治区专项", "自治区专项"),
        ("民族班", "民族班"),
        ("公费师范", "公费师范"),
        ("优师专项", "优师专项"),
        ("免费医学", "免费医学"),
        ("中外合作", "中外合作"),
        ("普通类", "普通类"),
        ("普通批", "普通类"),
        ("本科批", "普通类"),
    )
    for word, value in details:
        if word in s:
            return value
    return None


def _split_top(s, delimiters=",，、;；"):
    """按括号外的分隔符切分，保留嵌套括号内容。"""
    out = []
    buf = []
    depth = 0
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch in delimiters and depth == 0:
            item = "".join(buf).strip()
            if item:
                out.append(item)
            buf = []
        else:
            buf.append(ch)
    item = "".join(buf).strip()
    if item:
        out.append(item)
    return out


def _brackets(s):
    """提取所有括号内的片段（不递归展开）。"""
    out = []
    depth = 0
    start = None
    for i, ch in enumerate(s):
        if ch == "(":
            if depth == 0:
                start = i + 1
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                out.append(s[start:i])
                start = None
    return out


def _norm_city(raw):
    c = _norm(raw)
    c = re.sub(r"^(?:面向|为)", "", c)
    c = re.sub(r"(?:地区|区域)$", "", c)
    c = re.sub(r"(?:就业|招生|定向培养)$", "", c)
    c = c.strip(" :;,，；、")
    if not c:
        return None
    if c.endswith(("市", "县", "区", "盟", "旗")):
        return c
    if c.endswith("自治州"):
        return c
    # “滨州”“德州”是地级市名，不是“州”级行政区
    if c.endswith("州") and len(c) <= 3:
        return c + "市"
    if len(c) <= 6:
        return c + "市"
    return c


def _extract_city(s):
    # 面向XX就业 / 面向XX招生
    m = re.search(r"面向([^,，;；()（）]{2,24}?)(?:就业|招生)", s)
    if m:
        return _norm_city(m.group(1))
    # 为XX定向培养
    m = re.search(r"为([^,，;；()（）]{2,24}?)(?:定向培养)", s)
    if m:
        return _norm_city(m.group(1))
    return None


def _extract_direction(s):
    vals = []
    for m in re.finditer(r"([\u4e00-\u9fffA-Za-z0-9+]{2,20}方向)", s):
        v = m.group(1)
        if v not in ("培养方向", "专业方向"):
            vals.append(v)
    return list(dict.fromkeys(vals))


def _extract_campus(s):
    vals = []
    for m in re.finditer(r"([\u4e00-\u9fffA-Za-z0-9]{1,12}校区)", s):
        v = m.group(1)
        if v != "校区":
            vals.append(v)
    return list(dict.fromkeys(vals))


def _extract_language(s):
    # 明确的“语种:英语”“只招日语考生”等正向表述
    m = re.search(r"(?:外语语种|语种)\s*:?\s*(英语|日语|俄语|法语|德语|西班牙语|朝鲜语)", s)
    if m:
        return m.group(1)
    if "朝语文加试" in s:
        return "朝语文"
    if re.search(r"只招(英语|日语|俄语|法语|德语|西班牙语|朝鲜语)考生", s):
        return re.search(r"只招(英语|日语|俄语|法语|德语|西班牙语|朝鲜语)考生", s).group(1)
    # “非英语语种考生不宜报考”只是限制说明，不把英语当成要求
    if "非英语语种" in s or "非日语语种" in s:
        return None
    for word in _LANGUAGE_WORDS:
        if word in s and word not in ("朝语文",):
            return word
    return None


def _extract_restrictions(s):
    out = []
    for name, pat in _RESTRICTION_PATTERNS:
        if pat.search(s):
            out.append(name)
    return list(dict.fromkeys(out))


def _clean_token(t):
    t = re.sub(r"[。.;；,，、\s]+$", "", t.strip())
    if t.startswith("(") and t.endswith(")") and t.count("(") == t.count(")"):
        t = t[1:-1].strip()
    while t.endswith(")") and t.count(")") > t.count("("):
        t = t[:-1].rstrip("。.;；,，、 ")
    t = re.sub(r"^(?:(?:包含|含)[:：]?|专业[:：]?)", "", t)
    t = t.lstrip(":：")
    t = re.sub(r"专业$", "", t)
    return t


def _is_major_token(t):
    t = _clean_token(t)
    if len(t) < 2 or len(t) > 30 or t in ("专业", "方向", "本科", "专科"):
        return False
    if t.endswith(("方向", "校区", "大学", "学院")):
        return False
    if t in ("小学", "中学"):
        return False
    if any(k in t for k in (
        "色盲", "色弱", "视力", "身高", "面试", "政审", "语种", "学费", "住宿",
        "办学", "合作", "毕业", "学位", "学习", "就读", "年", "元", "条件", "为",
    )):
        return False
    return any(h in t for h in _MAJOR_HINTS)


def _extract_professional_list(s):
    candidates = []
    # 优先提取“包含专业:”后面的内容
    m = re.search(r"包含专业[:：]?(.+)", s)
    chunks = []
    if m:
        chunks.append(m.group(1))
    for b in _brackets(s):
        chunks.append(re.sub(r"^(?:包含)?专业[:：]?", "", b))
    # 允许“临床医学、口腔医学”这种不在括号里的纯列表
    chunks.append(s)

    for chunk in chunks:
        tokens = _split_top(chunk)
        majors = [_clean_token(t) for t in tokens]
        majors = [t for t in majors if _is_major_token(t)]
        if len(majors) >= 2:
            candidates.append(tuple(dict.fromkeys(majors)))
    if not candidates:
        return []
    # 取最长、最完整的清单
    return list(max(candidates, key=len))


def _extract_project_detail(s):
    """专项细分：国家专项/地方专项/高校专项/苏区专项等。"""
    details = (
        ("国家专项", "国家专项"),
        ("地方专项", "地方专项"),
        ("高校专项", "高校专项"),
        ("苏区专项", "苏区专项"),
        ("乡村振兴专项", "乡村振兴专项"),
    )
    for word, canonical in details:
        if word in s:
            return canonical
    return None


def _extract_projects(s):
    """返回 (projects, primary, level)；一个备注可能同时有中外合作+双学士等。"""
    found = []
    for pat, canonical in _PROJECT_RULES:
        if pat.search(s) and canonical not in found:
            found.append(canonical)
    level = None
    if "省属" in s:
        level = "省属"
    elif "国家" in s:
        level = "国家"
    elif "地方" in s:
        level = "地方"
    if not found:
        return [], None, level
    # 主项目优先取“中外合作/国际课程/公费/定向”等身份更强的项目
    priority = (
        "中外合作", "国际本科学术互认课程", "公费农科生", "公费师范生",
        "优师", "定向培养", "分段培养", "订单培养", "双学士学位",
    )
    primary = next((p for p in priority if p in found), found[0])
    return found, primary, level


def _unparsed(s, project, city, directions, campus, restrictions, languages, major_list):
    consumed = []
    for v in [project, city, *directions, *campus, *restrictions, *([languages] if languages else []), *major_list]:
        if v:
            consumed.append(v)
    leftovers = []
    for b in _brackets(s):
        b2 = b
        for c in consumed:
            b2 = b2.replace(c, "")
        b2 = b2.strip(" ,，;；:：()（）")
        if b2 and len(b2) >= 2:
            leftovers.append(b2)
    return list(dict.fromkeys(leftovers))


@lru_cache(maxsize=60000)
def _parse_cached(raw):
    s = _norm(raw)
    projects, project, level = _extract_projects(s) if s else ([], None, None)
    project_detail = _extract_project_detail(s) if s else None
    city = _extract_city(s) if s else None
    directions = _extract_direction(s) if s else []
    campus = _extract_campus(s) if s else []
    language = _extract_language(s) if s else None
    restrictions = _extract_restrictions(s) if s else []
    major_list = _extract_professional_list(s) if s else []
    # 学费只保留数字，不参与身份判断
    tuition = None
    m = re.search(r"(\d{3,6})\s*元(?:/年)?", s) if s else None
    if m:
        tuition = int(m.group(1))
    unparsed = _unparsed(s, project, city, directions, campus, restrictions, language, major_list) if s else []
    return {
        "raw": "" if raw is None else str(raw),
        "normalized": s,
        "core_text": _core_text(s),
        "project": project,
        "projects": list(projects),
        "project_detail": project_detail,
        "project_level": level,
        "employment_city": city,
        "training_direction": directions[0] if directions else None,
        "directions": list(directions),
        "campus": campus[0] if campus else None,
        "campuses": list(campus),
        "admission_restrictions": list(restrictions),
        "tuition": tuition,
        "language_requirement": language,
        "professional_list": list(major_list),
        "unparsed_text": list(unparsed),
        "parse_version": PARSE_VERSION,
    }


def parse_remark(raw):
    """解析单条备注；返回 dict（缓存对象，调用方不要修改）。"""
    return _parse_cached("" if raw is None else str(raw))


def cache_info():
    return _parse_cached.cache_info()
