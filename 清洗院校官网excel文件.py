# -*- coding: utf-8 -*-


import argparse
import os
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
import unicodedata

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

# ===============================
# 路径配置（不传参数时使用）
# ===============================
INPUT_FILE = r"C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC\data\陕西.xlsx"
OUTPUT_FILE = r"C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC\data\院校官网陕西数据.xlsx"
# 是否在同一文件里附带“核查报告”工作表；False = 只输出一张总表
KEEP_REPORT_SHEET = True
# 是否把标准化前的原科类（如“物理类”“理工”“不分文理”）追加到专业备注。
# False（默认）：备注只保留 = 源专业备注 + 批次/招生类型的末尾括号内容。
APPEND_RAW_SUBJECT_TO_REMARK = False
# 是否把“纯科类标记”从专业备注里剔除（如 (物理类)、(理/物理)、(物理组)、(文/历史)）。
# 这些是科类信息，备注里不需要；只删“内容全部由科类用词组成”的片段，
# 像“理科基地班”“应用物理学+…”这类真内容不会被误删。
DROP_SUBJECT_MARKER_IN_REMARK = True

# ===============================
# 原清洗脚本配置：保持原行为
# ===============================
# 同年匹配使用的清洗后16字段输出结构：保留上一版约定
# 新版B原始文件17列会按别名映射，未映射的原始列完整追加在后面
STANDARD_COLUMNS = [
    "院校", "省份", "数据颗粒度", "科类", "批次", "招生类型", "专业名称", "专业组",
    "最低分", "最高分", "平均分", "录取人数", "最低位次", "控制线", "层次", "计划性质",
]

# 清洗与后续同年匹配使用的附加列。原表没有则新增为空。
HELPER_COLUMNS = ["专业代码", "专业备注", "专业标签", "专业组备注"]

# 标准列整列为空时的兜底来源：源表常把同义信息另起一列（如“最低分位次”“控制分数线”），
# 只按表头映射会取到空列，导致整列数据丢失。这里按行兜底，主列有值就不动。
COLUMN_FALLBACKS = {
    "最低位次": ["最低分位次"],
    "控制线": ["控制分数线"],
}

# 用户最新B原始文件：17列（其中没有录取成绩及专业标签）
RAW_B_COLUMNS = [
    "院校", "省份", "数据颗粒度", "科类", "选科组合", "批次", "招生类型",
    "计划性质", "专业代码", "专业名称", "学院名称", "专业组名称", "专业组代码",
    "招生性别", "校区", "层次", "学制",
]


# 只用于取值的别名，不改变原有其它字段；新格式列始终放在前16列
COLUMN_ALIASES = {
    "院校": ["院校", "院校名称", "学校名称"],
    "省份": ["省份", "生源地", "招生省份"],
    "数据颗粒度": ["数据颗粒度"],
    "科类": ["科类", "科类（如 物理/理科）", "科类(如 物理/理科)"],
    "批次": ["批次", "录取批次"],
    "招生类型": ["招生类型", "招生类型（如 普通类）", "招生类型(如 普通类)"],
    "专业名称": ["专业名称"],
    "专业组": ["专业组", "专业组名称"],
    "最低分": ["最低分", "最低录取分"],
    "最高分": ["最高分", "最高录取分"],
    "平均分": ["平均分", "平均录取分"],
    "录取人数": ["录取人数", "录取数"],
    "最低位次": ["最低位次", "最低排名", "最低分位次"],
    "控制线": ["控制线", "省控线"],
    "层次": ["层次", "学历层次", "专业层次"],
    "计划性质": ["计划性质", "计划性质（如 非定向）", "计划性质(如 非定向)"],
    "专业代码": ["专业代码"],
    "专业备注": ["专业备注"],
    "专业标签": ["专业标签"],
    "专业组备注": ["专业组备注"],
}

FIELD_PROVINCE = "省份"
FIELD_MAJOR_NAME = "专业名称"
FIELD_SCHOOL_NAME = "院校"
FIELD_MAJOR_CODE = "专业代码"
FIELD_MAJOR_REMARK = "专业备注"
FIELD_SUBJECT_RAW = "科类"
FIELD_ELECTIVE = "选科组合"
FIELD_SUBJECT_STD = "科类"


def build_standard_headers(original_headers):
    """标准16列 + 原样保留的额外列 + 清洗所需补充列。

    返回 output_headers, output_to_source_indices, missing_standard,
    added_fields, source_has_professional_tag。
    注意只补字段结构，不擅自生成原文件没有的业务数值。
    """
    original_headers = [str(x).strip() if x is not None else "" for x in original_headers]
    # 原文件无表头的列仍需保留其值
    existing = set(x for x in original_headers if x)
    sanitized = [h or f"未命名列_{i + 1}" for i, h in enumerate(original_headers)]
    name_to_idx = {}
    for idx, name in enumerate(original_headers):
        if name and name not in name_to_idx:
            name_to_idx[name] = idx

    def source_index(canonical):
        for alias in COLUMN_ALIASES[canonical]:
            if alias in name_to_idx:
                return name_to_idx[alias]
        return None

    output_headers = list(STANDARD_COLUMNS)
    source_indices = [source_index(h) for h in STANDARD_COLUMNS]
    # 原始额外字段原样保留；若与标准列同名则已经在前16列出现，不再追加
    for idx, original_name in enumerate(sanitized):
        if original_name not in STANDARD_COLUMNS:
            new_name = original_name
            while new_name in output_headers:
                new_name += "_原列"
            output_headers.append(new_name)
            source_indices.append(idx)
    for h in HELPER_COLUMNS:
        if h not in output_headers:
            output_headers.append(h)
            source_indices.append(source_index(h))

    missing = [h for h in STANDARD_COLUMNS if source_index(h) is None]
    added = [h for h in STANDARD_COLUMNS + HELPER_COLUMNS if source_index(h) is None]
    tag_exists = "专业标签" in existing
    return output_headers, source_indices, missing, added, tag_exists

GLOBAL_GARBAGE_KEYWORDS = ["春季", "春考", "艺术类", "体育类", "单独考试", "单招", "对口", "专升本", "院校分", "征集", "美术类"]
OTHER_GARBAGE_KEYWORDS = ["艺术", "体育"]
GARBAGE_PROVINCE_KEYWORDS = ["西藏", "港澳台"]
# 只在“招生类型 / 批次”两列里判定的垃圾关键词：命中即整行删除。
# 五年专、高职分类不属于普通高考专业分口径；专升本/春季高考/单独考试是另一类升学考试；
# 艺体/音乐/美术/体育/艺术/舞蹈属于特殊类型招生。
SCOPED_GARBAGE_KEYWORDS = [
    "五年专", "高职分类", "艺体",
    "专升本", "春季高考", "单独考试",
    "音乐", "体育", "艺术", "美术", "舞蹈",
]
# 只在“科类”列里判定的垃圾关键词：命中即整行删除（如 科类=艺术(美术)、音乐类、舞蹈类）。
SUBJECT_GARBAGE_KEYWORDS = ["音乐", "体育", "艺术", "美术", "舞蹈"]
GLOBAL_GARBAGE_RE = re.compile("|".join(re.escape(x) for x in GLOBAL_GARBAGE_KEYWORDS))
OTHER_GARBAGE_RE = re.compile("|".join(re.escape(x) for x in OTHER_GARBAGE_KEYWORDS))
GARBAGE_PROVINCE_RE = re.compile("|".join(re.escape(x) for x in GARBAGE_PROVINCE_KEYWORDS))
SCOPED_GARBAGE_RE = re.compile("|".join(re.escape(x) for x in SCOPED_GARBAGE_KEYWORDS))
SUBJECT_GARBAGE_RE = re.compile("|".join(re.escape(x) for x in SUBJECT_GARBAGE_KEYWORDS))

# 批次/招生类型末尾的括号内容：(内容) 或 （内容），且必须位于字符串结尾
TRAILING_PAREN_RE = re.compile(r"([（(])([^（）()]*)([）)])\s*$")
# 括号里如果是这些“批次/招生类型类目词”，说明它本身就是批次名（如“普通类（本科批）”），
# 提取走会把批次字段掏空，所以保留原样不提取。
PAREN_KEEP_KEYWORDS = ("批", "本科", "专科", "高职", "普通类", "统考")
# 专业名称里合法出现的符号：顿号（如“土木、水利与海洋工程”）、加号（如“生物技术+园艺”双学位）
MAJOR_NAME_ALLOWED_SYMBOLS = {"、", "+"}

PREFIX_CODE_RE = re.compile(r"^\s*((?=[A-Za-z0-9#._+\-/]*[A-Za-z0-9#])[A-Za-z0-9#._+\-/]+)(?=[\u4e00-\u9fff])")
SUFFIX_CODE_RE = re.compile(r"(?<=[\u4e00-\u9fff])((?=[A-Za-z0-9#._+\-/]*[A-Za-z0-9#])[A-Za-z0-9#._+\-/]+)\s*$")
COMPREHENSIVE_PROVINCES = {"北京", "上海", "天津", "海南", "浙江", "山东"}
PHYSICS_KEYWORDS = ("理工", "物理", "物化", "理科")
HISTORY_KEYWORDS = ("文史", "历史", "文科")

# 与 same_year_score_match.py 的 B 字符集字段及别名一致。
B_CHAR_FIELDS = {
    "科类（如 物理/理科）": ["科类", "科类（如 物理/理科）", "科类(如 物理/理科)"],
    "批次": ["批次", "录取批次"],
    "招生类型（如 普通类）": ["招生类型（如 普通类）", "招生类型(如 普通类)", "招生类型"],
    "计划性质（如 非定向）": ["计划性质（如 非定向）", "计划性质(如 非定向)", "计划性质"],
    "专业代码": ["专业代码"],
    "专业备注": ["专业备注"],
    # 最新增补的四个字段也必须参与B内部重复判断。
    "招生性别": ["招生性别", "性别要求"],
    "专业组名称": ["专业组名称", "专业组"],
    "专业组代码": ["专业组代码", "院校专业组代码"],
    "校区": ["校区", "就读校区"],
}
KEY_FIELDS = {
    "生源地": ["生源地", "招生省份", "省份"],
    "院校名称": ["院校名称", "学校名称", "院校"],
    "科类": ["科类"],
    "专业名称": ["专业名称"],
    "专业标签": ["专业标签"],
}
_KEY_JOINER = "||"
_CHAR_RE = re.compile(r"[A-Za-z\u4e00-\u9fff]")
# 这4列除了参与原先的中英文字集合，还把字段完整值作为有名称的token。
# 因为字符集会去掉数字：专业组001与002、专业组1组与2组必须能区分。
# 除字面字符外，还把这些字段的完整值作为 token 参与判重（字段名 -> 报告里显示的名字）。
# 招生类型必须在内：否则“普通类-2”与“普通类-3”只差数字，会被当成同一字符集而误判重复。
NEW_CHAR_FIELDS = {
    "招生性别": "招生性别",
    "专业组名称": "专业组名称",
    "专业组代码": "专业组代码",
    "校区": "校区",
    "招生类型（如 普通类）": "招生类型",
}
_SPACE_RE = re.compile(r"\s+")
SUBJECT_NORMALIZE_MAP = {
    "文科": "历史", "文史": "历史", "历史类": "历史", "历史": "历史",
    "理科": "物理", "理工": "物理", "物理类": "物理", "物理": "物理", "综合": "综合",
}


def get_text(value):
    return "" if value is None else str(value).strip()


def ensure_output_column(headers, field_name):
    if field_name in headers:
        return headers.index(field_name)
    headers.append(field_name)
    return len(headers) - 1


def normalize_province(value):
    s = get_text(value)
    for p in COMPREHENSIVE_PROVINCES:
        if p in s:
            return p
    return s


def check_garbage_row(text_values, province_idx, exempt_indexes, scoped_indexes=(),
                      subject_idx=None):
    """返回 (命中关键词, 命中列下标, 命中规则) 或 False。

    scoped_indexes：只在“招生类型 / 批次”两列上判定的专项关键词
        （五年专、高职分类、专升本、春季高考、单独考试、艺体、音乐、体育、艺术、美术、舞蹈）。
    subject_idx：只看“科类”列判定的专项关键词（音乐、体育、艺术、美术、舞蹈）。
    """
    if province_idx is not None and province_idx < len(text_values):
        m = GARBAGE_PROVINCE_RE.search(text_values[province_idx])
        if m:
            return m.group(0), province_idx, "生源地垃圾数据"
    # 科类专项：科类里带音乐/体育/艺术/美术/舞蹈，整行删除
    if subject_idx is not None and 0 <= subject_idx < len(text_values):
        text = text_values[subject_idx]
        if text:
            m = SUBJECT_GARBAGE_RE.search(text)
            if m:
                return m.group(0), subject_idx, "科类专项关键词"
    # 招生类型/批次专项：命中即整行删除（其他列出现同样字样不删，避免误伤专业名称）
    for idx in scoped_indexes:
        if idx is None or idx < 0 or idx >= len(text_values):
            continue
        text = text_values[idx]
        if not text:
            continue
        m = SCOPED_GARBAGE_RE.search(text)
        if m:
            return m.group(0), idx, "招生类型/批次专项关键词"
    for idx, text in enumerate(text_values):
        if not text:
            continue
        m = GLOBAL_GARBAGE_RE.search(text)
        if m:
            return m.group(0), idx, "全局垃圾关键词"
        if idx not in exempt_indexes:
            m = OTHER_GARBAGE_RE.search(text)
            if m:
                return m.group(0), idx, "非专业/院校字段包含艺术体育"
    return False


_PAREN_OPEN = "（("
_PAREN_CLOSE = "）)"


def split_major_remark_at_first_parenthesis(text):
    """把专业名称里【所有】括号内容整体搬到备注，名称只保留括号外的文字。

    原实现只截第一个括号之后的全部内容，遇到“软件工程(中外合作办学)专业”会产出
    “中外合作办学)专业”这种带残括号的串，遇到嵌套括号也会截断。这里改成按括号配对提取：

    汉语言文学(师范)                      -> ('汉语言文学', ['师范'])
    软件工程(中外合作办学)专业              -> ('软件工程专业', ['中外合作办学'])
    会计学(含会计学、财务管理(ACCA))        -> ('会计学', ['含会计学、财务管理(ACCA)'])
    机械制造(中外合作办学)(只招男生)         -> ('机械制造', ['中外合作办学', '只招男生'])
    括号不闭合                              -> 原样返回，不动名称
    """
    text = get_text(text)
    if not text:
        return text, []
    buf = []
    remarks = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in _PAREN_OPEN:
            depth = 1
            j = i + 1
            while j < n and depth:
                if text[j] in _PAREN_OPEN:
                    depth += 1
                elif text[j] in _PAREN_CLOSE:
                    depth -= 1
                j += 1
            if depth:  # 括号不闭合：整段原样保留，避免把名称切坏
                buf.append(text[i:])
                break
            inner = text[i + 1:j - 1].strip()
            if inner:
                remarks.append(inner)
            i = j
            continue
        buf.append(ch)
        i += 1
    return "".join(buf).strip(), remarks


def extract_major_code(text):
    text = get_text(text)
    if not text:
        return "", ""
    m = PREFIX_CODE_RE.match(text)
    if m:
        return m.group(1).strip(), text[m.end():].strip()
    m = SUFFIX_CODE_RE.search(text)
    if m:
        return m.group(1).strip(), text[:m.start()].strip()
    return "", text


def merge_remark(old_remark, new_remarks):
    result = []
    old = get_text(old_remark)
    if old:
        result.append(old)
    for x in new_remarks:
        x = get_text(x)
        if x and x not in result:
            result.append(x)
    return "；".join(result)


def append_raw_subject_to_remark(existing_remark, original_subject):
    """把标准化前的科类保存在备注中，例：既有备注；(理工)。

    无原科类不追加；重复执行时若备注已存在独立同名片段，则不重复追加。
    """
    raw = get_text(original_subject)
    if not raw:
        return existing_remark
    subject_note = f"({raw})"  # 要求英文括号
    parts = [part.strip() for part in get_text(existing_remark).split("；") if part.strip()]
    if subject_note not in parts:
        parts.append(subject_note)
    return "；".join(parts)


# 括号里若是这些“无用信息”，也不提取（留在原字段）：
#   纯数字（如 (2)）、选科组合（如 (理工/理科)、(物理+化学)、(物化3)、(不限)）
_PAREN_DIGITS_RE = re.compile(r"^[\d\s.]+$")
_SUBJECT_CHARS = set("物理文史化学生物政治地理技术综不限选考再首科目组类等和或及思想工历")
_SUBJECT_SEPS = set("+＋/、,，-－—· 　0123456789()（）")


def is_useless_paren_content(content):
    """括号内容是否属于“没必要搬到备注”的信息。

    (2) (3) (统考) (理工/理科) (物理+化学) (物化3) (不限) (思想政治) -> True
    (面向福建) (中外合作办学) (3+2分段培养) (平行志愿投档) (NIIT)        -> False
    """
    text = get_text(content)
    if not text:
        return True
    if _PAREN_DIGITS_RE.fullmatch(text):
        return True
    core = "".join(ch for ch in text if ch not in _SUBJECT_SEPS)
    if not core:
        return True
    if not any(w in core for w in ("物", "理", "史", "文", "化", "生", "政", "地", "技", "不限", "选科")):
        return False
    return all(ch in _SUBJECT_CHARS for ch in core)


# 专业组名称里“学院/大学 + 数字 + 专业”的数字，(如 宿迁学院05专业组（142605） -> 05)
GROUP_CODE_RE = re.compile(r"(?:学院|大学)\s*[（(]?\s*(\d{1,4})\s*[)）]?\s*专业")

# 纯科类标记允许出现的字：科类用词 + 数字（物理1/物理2 这类）+ 连接符
_SUBJECT_MARK_CHARS = set("物理历史文科组类综合改革不分首选再科目等和或及普通工0123456789")
_SUBJECT_MARK_SEPS = set("/、-—－·,， 　()（）[]【】")


def is_subject_marker(segment):
    """判断一个备注片段是否“只是科类标记”。

    例：(物理类)、(理/物理)、(物理组)、(文/历史)、(综合改革物理类) -> True
        (中外合作办学)、(师范)、(理科基地班)、(物理+化学)           -> False
    """
    text = get_text(segment)
    if not text:
        return False
    core = "".join(ch for ch in text if ch not in _SUBJECT_MARK_SEPS)
    if not core:
        return False
    if not any(ch in core for ch in "物理史文"):
        return False
    return all(ch in _SUBJECT_MARK_CHARS for ch in core)


def unwrap_single_paren(text):
    """整段被一对括号包住时返回括号内内容，否则返回 None。"""
    t = get_text(text)
    if len(t) < 2 or t[0] not in _PAREN_OPEN or t[-1] not in _PAREN_CLOSE:
        return None
    inner = t[1:-1]
    if inner.count("(") != inner.count(")") or inner.count("（") != inner.count("）"):
        return None
    return inner.strip()


def drop_subject_markers(remark):
    """把备注里“纯科类标记”和“无用括号”（纯数字/选科/(统考)）的片段去掉，其余保持原顺序。"""
    parts = [p.strip() for p in get_text(remark).split("；") if p.strip()]
    kept = []
    for part in parts:
        if is_subject_marker(part):
            continue
        inner = unwrap_single_paren(part)
        if inner is not None:
            if any(kw in inner for kw in PAREN_KEEP_KEYWORDS):
                continue
            if is_useless_paren_content(inner):
                continue
        kept.append(part)
    return "；".join(kept)


def pop_trailing_parentheses(text):
    """取出字符串【末尾】连续括号里的内容，并返回去掉这些括号后的剩余文本。

    只处理“最后一个字符就是右括号”的情况，因此
    '本科批(面向福建)'    -> ('本科批', ['(面向福建)'])
    '普通类高职(专科)批'  -> ('普通类高职(专科)批', [])   # 末尾是“批”，不在括号内，不处理
    '(面向福建)'          -> ('', ['(面向福建)'])
    括号内容统一改写为英文圆括号，与“原科类”(理工) 的写法保持一致，便于去重比较。
    """
    original = get_text(text)
    text = original
    parts = []
    while True:
        m = TRAILING_PAREN_RE.search(text)
        if not m:
            break
        # 去掉括号内容里的所有空白，保证“面向 福建”与“面向福建”能被判为同一串、只写一次
        content = _SPACE_RE.sub("", m.group(2))
        if not content:
            break
        if any(kw in content for kw in PAREN_KEEP_KEYWORDS):
            # 括号里是批次/类型类目词本身（如“普通类（本科批）”）：保留原样，不掏空字段
            break
        if is_useless_paren_content(content):
            # 纯数字/选科这类无用括号：不搬到备注，原样留在字段里
            break
        remainder = text[:m.start()].strip()
        if not remainder:
            # 整个单元格就是括号内容（如“(面向平潭)”）：不属于“末尾后缀”，保持原样不动
            return original, []
        parts.append(f"({content})")
        text = remainder
    parts.reverse()  # 还原原文顺序
    return text, parts


def extract_major_name_symbols(name):
    """对【清洗后的】专业名称检查标点(P)、符号(S)、空白(Z)及控制字符(C)。

    汉字、其他文字和数字本身不判为符号；可检查 / + · - （） 、 空格、​ 等。
    返回去重后的实际可疑字符，按首次出现的顺序。
    """
    symbols = []
    for char in get_text(name):
        if char in MAJOR_NAME_ALLOWED_SYMBOLS:
            continue
        if unicodedata.category(char)[0] in {"P", "S", "Z", "C"}:
            if char not in symbols:
                symbols.append(char)
    return symbols


def classify_subject_by_text(text):
    text = get_text(text)
    if not text:
        return ""
    if any(k in text for k in PHYSICS_KEYWORDS):
        return "物理"
    if any(k in text for k in HISTORY_KEYWORDS):
        return "历史"
    return ""


def generate_subject(province, raw_subject, elective):
    if normalize_province(province) in COMPREHENSIVE_PROVINCES:
        return "综合", "生源地"
    result = classify_subject_by_text(raw_subject)
    if result:
        return result, FIELD_SUBJECT_RAW
    result = classify_subject_by_text(elective)
    if result:
        return result, FIELD_ELECTIVE
    return "", ""


# ===============================
# 与同年匹配项目一致的键/字符集
# ===============================
def normalize_match_value(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value).strip()
    return _SPACE_RE.sub(" ", str(value).strip().replace("\u3000", " "))


def normalize_match_province(value):
    text = _SPACE_RE.sub("", normalize_match_value(value))
    replace = {
        "内蒙古自治区": "内蒙古", "广西壮族自治区": "广西", "宁夏回族自治区": "宁夏",
        "新疆维吾尔自治区": "新疆", "西藏自治区": "西藏",
        "香港特别行政区": "香港", "澳门特别行政区": "澳门",
    }
    if text in replace:
        return replace[text]
    return text[:-1] if text.endswith(("省", "市")) and len(text) > 2 else text


def normalized_key_part(field, value):
    text = normalize_match_value(value)
    if field == "生源地":
        return normalize_match_province(text)
    compact = _SPACE_RE.sub("", text)
    if field == "科类":
        return SUBJECT_NORMALIZE_MAP.get(compact, compact)
    return compact


def find_idx(headers, aliases):
    # 字段别名须与已有同年匹配项目保持一致；仅使用首个命中列。
    mapping = {str(v).strip(): i for i, v in enumerate(headers) if v is not None}
    for alias in aliases:
        if alias in mapping:
            return mapping[alias]
    return None


def resolve_indices(headers):
    key_cols = {k: find_idx(headers, names) for k, names in KEY_FIELDS.items()}
    char_cols = {k: find_idx(headers, names) for k, names in B_CHAR_FIELDS.items()}
    return key_cols, char_cols


def make_match_key(row, key_cols, include_label):
    fields = list(KEY_FIELDS) if include_label else list(KEY_FIELDS)[:4]
    parts = []
    for name in fields:
        idx = key_cols[name]
        if idx is None:
            return ""
        value = row[idx] if idx < len(row) else None
        parts.append(normalized_key_part(name, value))
    return _KEY_JOINER.join(parts) if any(parts) else ""


def make_b_charset(row, char_cols):
    """原6列 + 新4列：文字逐字去重，新增4列还附加完整值token。

    例：专业组代码 001 -> "字段:专业组代码=001"，即使没有中英文字符也参与判重。
    空字段不生成任何token；只影响字符集，不改变四/五字段主键定义。
    """
    combined = "".join(
        normalize_match_value(row[idx]).lower()
        for idx in char_cols.values()
        if idx is not None and idx < len(row)
    )
    result = set(_CHAR_RE.findall(combined))
    for field_key, token_name in NEW_CHAR_FIELDS.items():
        idx = char_cols.get(field_key)
        if idx is None or idx >= len(row):
            continue
        raw = normalize_match_value(row[idx]).strip()
        if raw:
            # 字段名隔离：避免专业组代码与其他字段的相同文本混淆。
            value = unicodedata.normalize("NFKC", raw).casefold()
            result.add(f"字段:{token_name}={value}")
    return frozenset(result)


def write_single_table(
    cleaned_path,
    output_path,
    input_row_nums,
    *,
    source_has_professional_tag=False,
    missing_input_columns=None,
    auto_added_columns=None,
    keep_report_sheet=True,
):
    """把清洗后的【全部行】写进一张总表，正常行与待人工行都保留。

    - 行序与清洗结果（即原始文件顺序）一致，不拆文件、不剔除任何有效行。
    - 末尾统一追加核验列，用“人工处理原因”区分：为空即正常，有值即需人工看。
    - 四/五字段重复判定、字符集规则、字段异常口径与原脚本完全一致，只是不再分流。
    - keep_report_sheet=True 时在同一文件里多写一张“核查报告”工作表（统计 + 重复组明细）。

    返回统计信息，供调用方打印与行数校验。
    """
    # ---------- 第一遍：读全量清洗结果，算主键、字符集、字段异常 ----------
    rwb = load_workbook(cleaned_path, read_only=True, data_only=True)
    try:
        it = rwb.worksheets[0].iter_rows(values_only=True)
        headers = [get_text(x) for x in next(it)]
        key_cols, char_cols = resolve_indices(headers)
        missing = [name for name in list(KEY_FIELDS)[:4] if key_cols[name] is None]
        if missing:
            raise ValueError("清洗完成，但生成总表需要主键列：" + "、".join(missing))
        # 自动新增的空“专业标签”只能作表结构占位，不能参与五字段判重。
        label_exists = source_has_professional_tag and key_cols["专业标签"] is not None
        label_seen_value = False  # 专业标签列是否真的有值（列存在但整列为空时按无标签处理）
        missing_chars = [name for name, idx in char_cols.items() if idx is None]

        basic_groups = defaultdict(list)
        detail_groups = defaultdict(list)
        rows_meta = {}  # 清洗行号 -> (四字段键, 五字段键, 字符集合)
        field_issues = {}  # 清洗行号 -> [原因]；独立于重复组，命中即标记人工
        abnormal_symbols = {}  # 清洗行号 -> 实际异常符号
        major_idx = key_cols["专业名称"]
        subject_idx = key_cols["科类"]
        for clean_row, values in enumerate(it, start=2):
            # 只读模式会省略行尾空单元格，行元组可能比表头短；
            # 先补齐，否则取“专业标签”这类末尾列会 IndexError。
            if len(values) < len(headers):
                values = tuple(values) + (None,) * (len(headers) - len(values))
            four = make_match_key(values, key_cols, False)
            five = make_match_key(values, key_cols, True) if label_exists else ""
            chars = make_b_charset(values, char_cols)
            rows_meta[clean_row] = (four, five, chars)
            # 在完整清洗结果上判定；不存在特殊符号则不新增原因。
            major_name = get_text(values[major_idx])
            cleaned_subject = get_text(values[subject_idx])
            symbols = extract_major_name_symbols(major_name)
            issues = []
            if symbols:
                issues.append("专业名称含符号")
                abnormal_symbols[clean_row] = symbols
            if not cleaned_subject:
                issues.append("科类为空")
            if issues:
                field_issues[clean_row] = issues
            if four:
                basic_groups[(four, chars)].append(clean_row)
            if label_exists and five:
                label_value = get_text(values[key_cols["专业标签"]])
                if label_value:
                    label_seen_value = True
                    detail_groups[(five, chars)].append(clean_row)
    finally:
        rwb.close()

    # 列存在但整列为空 == 没有可用的专业标签，退出五字段判重，避免报告口径误导。
    label_column_empty = bool(label_exists and not label_seen_value)
    if label_column_empty:
        label_exists = False

    all_basic = {key: rows for key, rows in basic_groups.items() if len(rows) >= 2}
    all_detail = {key: rows for key, rows in detail_groups.items() if len(rows) >= 2}
    # 不依赖外部匹配报告：B内部所有符合条件的重复候选组都标注为待人工。
    basic_kept, detail_kept = all_basic, all_detail

    def sorted_groups(groups):
        return sorted(groups.items(), key=lambda x: (x[0][0], "".join(sorted(x[0][1]))))

    # 给两种重复组生成稳定的 ID，不影响原来的重复识别口径。
    basic_id = {}
    detail_id = {}
    for n, (_key, rows) in enumerate(sorted_groups(basic_kept), start=1):
        for r in rows:
            basic_id[r] = f"B{n:05d}"
    for n, (_key, rows) in enumerate(sorted_groups(detail_kept), start=1):
        for r in rows:
            detail_id[r] = f"D{n:05d}"

    def review_reasons(clean_row):
        reasons = []
        if clean_row in basic_id:
            reasons.append("四字段主键+字符集重复")
        if clean_row in detail_id:
            reasons.append("五字段主键+字符集重复")
        reasons.extend(field_issues.get(clean_row, []))
        return "；".join(reasons)

    # ---------- 第二遍：逐行写总表（正常行 + 待人工行，一行不少） ----------
    meta_headers = [
        "数据状态", "人工处理原因",
        "原始B文件行号", "分流前清洗B行号",
        "四字段重复组ID", "五字段重复组ID",
        "专业名称异常符号", "人工核验结论", "人工备注",
    ]
    output = Workbook(write_only=True)
    ws_main = output.create_sheet("全量数据")
    header_font = Font(bold=True)
    header_cells = []
    for name in headers + meta_headers:
        cell = WriteOnlyCell(ws_main, value=name)
        cell.font = header_font
        header_cells.append(cell)
    ws_main.append(header_cells)

    normal_rows = review_rows = 0
    src_wb = load_workbook(cleaned_path, read_only=True, data_only=True)
    try:
        src_it = src_wb.worksheets[0].iter_rows(values_only=True)
        next(src_it)  # 跳过表头
        for clean_row, row in enumerate(src_it, start=2):
            # 读写模式可能省略行尾空值；补齐宽度，避免新增核验列整体左移。
            fixed_row = list(row[:len(headers)])
            fixed_row.extend([None] * (len(headers) - len(fixed_row)))
            reason = review_reasons(clean_row)
            if reason:
                review_rows += 1
                status, verdict = "待人工处理", "待核验"
            else:
                normal_rows += 1
                status, verdict = "正常", ""
            source_row = input_row_nums[clean_row - 2] if clean_row - 2 < len(input_row_nums) else None
            ws_main.append(fixed_row + [
                status, reason, source_row, clean_row,
                basic_id.get(clean_row, ""), detail_id.get(clean_row, ""),
                "".join(abnormal_symbols.get(clean_row, [])), verdict, "",
            ])
    finally:
        src_wb.close()

    # 表头行加筛选，方便直接按“人工处理原因”筛出待人工行。
    # 说明：写模式（write_only）下冻结窗格不会写入文件，只能保留筛选。
    total_cols = len(headers) + len(meta_headers)
    ws_main.auto_filter.ref = f"A1:{get_column_letter(total_cols)}{normal_rows + review_rows + 1}"

    # ---------- 可选的核查报告（同一文件第二张工作表） ----------
    if keep_report_sheet:
        ws_info = output.create_sheet("核查报告")
        report_headers = [
            "重复组ID", "分组类型", "组内条数", "原始B文件行号", "分流前清洗B行号",
            "四字段基础主键", "五字段详细主键", "B字符集合", "字符集合长度",
            "B字符集是否为空", "五字段同集合条数", "核验提示",
        ]
        summary_rows = [
            ("指标", "结果"),
            ("分流前有效B行数", len(rows_meta)),
            ("总表行数（正常 + 待人工）", len(rows_meta)),
            ("正常行数（人工处理原因为空）", normal_rows),
            ("待人工处理行数", review_rows),
            ("专业名称含符号行数", sum("专业名称含符号" in issues for issues in field_issues.values())),
            ("科类为空行数", sum("科类为空" in issues for issues in field_issues.values())),
            ("字段异常行数（两类去重）", len(field_issues)),
            ("字段异常与重复同时命中行数", sum(r in basic_id or r in detail_id for r in field_issues)),
            ("四字段重复组数（全部候选）", len(all_basic)),
            ("四字段重复行数（全部候选）", sum(map(len, all_basic.values()))),
            ("五字段重复组数（全部候选）", len(all_detail)),
            ("五字段重复行数（全部候选）", sum(map(len, all_detail.values()))),
            ("原始B文件是否存在专业标签",
             "是" if label_exists else (
                 "否（该列存在但整列为空）：不参与五字段判重" if label_column_empty
                 else "否：补充空列但不参与五字段判重")),
            ("新16字段中输入缺失的列", "、".join(missing_input_columns or []) or "无"),
            ("自动新增的列", "、".join(auto_added_columns or []) or "无"),
            ("字符集使用字段", "、".join(B_CHAR_FIELDS.keys())),
            ("B文件缺失的字符集源字段", "、".join(missing_chars) if missing_chars else "无"),
            ("字符集合规则", "10列的中英文字母去重；其中 招生性别/专业组名称/专业组代码/校区/招生类型 另外保留字段级完整值token"
                                "（包含数字与符号，区分001/002、1组/2组、普通类-2/普通类-3）"),
            ("说明", "仅检测B内部重复候选；同字符集合不代表A/B正确匹配"),
            ("行号说明", "“原始B文件行号”对应输入Excel行号；“分流前清洗B行号”与本表该行的Excel行号一致（全程不再分流删除，行号不会错位）"),
            ("人工处理说明", "重复组、清洗后专业名称含符号或科类为空的记录仍留在总表，只在“人工处理原因”列标注；多原因合并成一条"),
            ("符号识别口径", "清洗后的专业名称如含标点、数学符号、特殊符号、空格或不可见字符，标记待人工；"
                              "中文/英文字母及数字正常；顿号「、」与加号「+」属合法写法，不标记"),
            ("专业组名称提取", "专业组名称形如“宿迁学院05专业组（142605）”时，把 05 提取到“专业组备注”；名称本身不改"),
            ("无用小括号不提取", "括号内容为纯数字（如(2)）、选科组合（如(理工/理科)、(物理+化学)、(物化3)、(不限)）、(统考)、(本科) 等时不搬到专业备注"),
            ("空列兜底", "最低位次为空时取源表“最低分位次”；控制线为空时取“控制分数线”；主列有值不受影响"),
            ("专业备注清理", "剔除纯科类标记片段（物理类、理/物理、物理组、文/历史…），保留中外合作办学、师范、分段培养等真实内容"
                              if DROP_SUBJECT_MARKER_IN_REMARK else "不清理备注中的科类标记"),
            ("原科类处理方式",
             "原科类只用于推导标准科类，不写入专业备注" if not APPEND_RAW_SUBJECT_TO_REMARK
             else "先把标准化前非空的科类用英文括号追加到专业备注，再覆盖科类字段"),
            ("批次/招生类型括号处理", "只取【末尾】括号内容（如“本科批(面向福建)”提取“面向福建”），去重后并入专业备注，原字段去掉括号部分；"
                                        "括号内若是 批/本科/专科/高职/普通类 等批次类目词（如“普通类（本科批）”）则保留原样不提取；"
                                        "末尾不是括号（如“普通类高职(专科)批”）则不处理"),
            ("垃圾数据规则（全局）", "、".join(GLOBAL_GARBAGE_KEYWORDS) + "；另在非专业/院校字段命中：" + "、".join(OTHER_GARBAGE_KEYWORDS)),
            ("垃圾数据规则（仅招生类型/批次）", "、".join(SCOPED_GARBAGE_KEYWORDS) + "（命中即整行删除，其它列出现同样字样不删）"),
    ("垃圾数据规则（仅科类）", "、".join(SUBJECT_GARBAGE_KEYWORDS) + "（科类里出现即整行删除）"),
        ]
        for item in summary_rows:
            ws_info.append(list(item))

        # 重复组明细：四/五字段合并到这张报告里，便于对照主表组ID
        ws_info.append([])
        ws_info.append(["重复组明细（四字段 + 五字段）"])
        ws_info.append(report_headers)

        def append_group_rows(groups, group_ids, kind):
            count = 0
            for (group_key, chars), indices in sorted_groups(groups):
                charset = "".join(sorted(chars))
                for cr in sorted(indices):
                    four, five, _chars = rows_meta[cr]
                    five_count = len(detail_groups.get((five, chars), ())) if label_exists else None
                    note = "空字符集，无有效可比文本" if not chars else "主键及字符集相同，需人工核验"
                    if kind == "四字段" and label_exists and five_count == 1:
                        note += "；五字段键不相同或唯一"
                    source_row = input_row_nums[cr - 2] if cr - 2 < len(input_row_nums) else None
                    ws_info.append([
                        group_ids[cr], kind, len(indices), source_row, cr,
                        four, five or "", charset, len(chars), "是" if not chars else "否",
                        five_count, note,
                    ])
                    count += 1
            return count

        basic_count = append_group_rows(basic_kept, basic_id, "四字段")
        detail_count = append_group_rows(detail_kept, detail_id, "五字段")
    else:
        basic_count = detail_count = 0

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    output.save(output_path)
    return {
        "total_clean_rows": len(rows_meta),
        "normal_rows": normal_rows,
        "review_rows": review_rows,
        "basic_groups": len(basic_kept),
        "basic_rows": basic_count,
        "detail_groups": len(detail_kept),
        "detail_rows": detail_count,
        "label_exists": label_exists,
        "label_column_empty": label_column_empty,
        "missing_char_cols": missing_chars,
        "name_symbol_rows": sum("专业名称含符号" in v for v in field_issues.values()),
        "empty_subject_rows": sum("科类为空" in v for v in field_issues.values()),
        "field_issue_rows": len(field_issues),
    }

def _make_temp_xlsx(parent_dir: str, prefix: str) -> str:
    """在输出目录创建临时 Excel 路径，保证大文件处理时不占用整表内存。"""
    fd, path = tempfile.mkstemp(prefix=prefix, suffix=".xlsx", dir=parent_dir)
    os.close(fd)
    return path


def process_excel_fast(input_file, output_file="", *, keep_report_sheet=KEEP_REPORT_SHEET):
    """清洗后输出【一张总表】：正常行与待人工行全部保留，只用“人工处理原因”标注。"""
    start_time = time.time()
    if not os.path.isfile(input_file):
        raise FileNotFoundError(f"找不到输入Excel：{input_file}")
    if not output_file:
        folder = os.path.dirname(input_file)
        name = os.path.splitext(os.path.basename(input_file))[0]
        output_file = os.path.join(folder, f"{name}_清洗后.xlsx")
    if os.path.abspath(input_file) == os.path.abspath(output_file):
        raise ValueError("输入与输出路径必须不同，避免覆盖原始文件")
    Path(output_file).parent.mkdir(parents=True, exist_ok=True)
    source_dir = str(Path(output_file).parent)

    # 先生成完整清洗数据【仅临时保存】，再在它基础上一次性写出总表。
    # 不在正式路径上先写全量，防止异常中断时残留半成品。
    temporary_clean = _make_temp_xlsx(source_dir, ".b_clean_before_merge_")
    temporary_final = _make_temp_xlsx(source_dir, ".b_single_table_")
    try:
        wb_in = load_workbook(input_file, read_only=True, data_only=False)
        try:
            ws_in = wb_in.worksheets[0]
            # 读取单元格对象，以保留代码列的 Excel 数字显示格式（例如 0001）。
            row_iter = ws_in.iter_rows(values_only=False)
            try:
                header_raw = [cell.value for cell in next(row_iter)]
            except StopIteration:
                raise ValueError("输入Excel的第一个Sheet为空")
            raw_headers = [get_text(x) for x in header_raw]
            headers, source_indices, missing_std_cols, auto_added_cols, tag_was_present = build_standard_headers(raw_headers)
            # 科类/专业名称/省份为核心清洗字段：字段缺失时拒绝把整表当成空白清洗。
            for required in (FIELD_PROVINCE, FIELD_MAJOR_NAME):
                if not any(alias in raw_headers for alias in COLUMN_ALIASES[required]):
                    raise ValueError(f"B原始文件缺少必要字段：{required}，当前表头={raw_headers}")
            province_idx = headers.index(FIELD_PROVINCE)
            name_idx = headers.index(FIELD_MAJOR_NAME)
            school_idx = headers.index(FIELD_SCHOOL_NAME)
            raw_subject_idx = headers.index(FIELD_SUBJECT_RAW)
            elective_idx = headers.index(FIELD_ELECTIVE) if FIELD_ELECTIVE in headers else None
            code_idx = headers.index(FIELD_MAJOR_CODE)
            remark_idx = headers.index(FIELD_MAJOR_REMARK)
            subject_idx = headers.index(FIELD_SUBJECT_STD)
            # 原始额外字段里若有“院校名称/学校名称”，它也是院校字段，不应误作艺术体育垃圾关键词。
            exempt_indexes = {name_idx, school_idx}
            # 学院名称是院系实体名称，可能含“艺术/体育”，不应因字面命中而误删普通类数据。
            exempt_indexes.update(i for i, h in enumerate(headers) if h in ("院校名称", "学校名称", "学院名称"))
            # 兜底列索引：[(标准列下标, [备用列下标...])]
            fallback_pairs = []
            for std_name, alt_names in COLUMN_FALLBACKS.items():
                if std_name not in headers:
                    continue
                alt_ids = [headers.index(a) for a in alt_names if a in headers]
                if alt_ids:
                    fallback_pairs.append((headers.index(std_name), alt_ids))
            # 招生类型/批次专项关键词只在这两列判定（STANDARD_COLUMNS 保证两列一定存在）。
            scoped_indexes = tuple(
                i for i, h in enumerate(headers) if h in ("招生类型", "批次")
            )
            # 科类专项关键词只看科类列
            subject_idx = headers.index("科类") if "科类" in headers else None
            wb_out = Workbook(write_only=True)
            ws_out = wb_out.create_sheet(title=ws_in.title)
            ws_out.append(headers)
            total = deleted = kept = code_count = remark_count = 0
            batch_type_remark_count = 0
            group_code_extracted = 0
            group_name_idx = headers.index("专业组名称") if "专业组名称" in headers else None
            group_remark_idx = headers.index("专业组备注") if "专业组备注" in headers else None
            subject_mark_removed = 0
            fallback_fill = 0
            batch_idx = headers.index("批次")
            atype_idx = headers.index("招生类型")
            source_row_by_cleaned_row = []
            subject_counter = Counter()
            keyword_counter = Counter()
            rule_counter = Counter()
            for original_row, row_cells in enumerate(row_iter, start=2):
                total += 1
                row_values = [
                    row_cells[i].value if i is not None and i < len(row_cells) else None
                    for i in source_indices
                ]
                # 代码字段统一写成字符串。如果源单元格以数字保存、但格式为0000，
                # 保留Excel显示出来的前导0；源表本身已丢0且无格式时无法反推。
                for out_idx, col_name in enumerate(headers):
                    if not col_name.endswith(("代码", "代号")):
                        continue
                    src_idx = source_indices[out_idx]
                    if src_idx is None or src_idx >= len(row_cells):
                        continue
                    value = row_values[out_idx]
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        if isinstance(value, float) and not value.is_integer():
                            row_values[out_idx] = str(value)
                            continue
                        code_num = int(value)
                        fmt = str(row_cells[src_idx].number_format or "").strip()
                        if re.fullmatch(r"0{2,}", fmt):
                            row_values[out_idx] = f"{code_num:0{len(fmt)}d}"
                        else:
                            row_values[out_idx] = str(code_num)
                # 空列兜底：主列为空时用备用列补（最低位次<-最低分位次、控制线<-控制分数线）
                for std_idx, alt_ids in fallback_pairs:
                    if get_text(row_values[std_idx]):
                        continue
                    for alt_idx in alt_ids:
                        alt_value = get_text(row_values[alt_idx])
                        if alt_value:
                            row_values[std_idx] = row_values[alt_idx]
                            fallback_fill += 1
                            break
                text_values = [get_text(x) for x in row_values]
                garbage = check_garbage_row(text_values, province_idx, exempt_indexes,
                                            scoped_indexes, subject_idx=subject_idx)
                if garbage:
                    deleted += 1
                    keyword_counter[garbage[0]] += 1
                    rule_counter[garbage[2]] += 1
                    continue
                kept += 1
                while len(row_values) < len(headers):
                    row_values.append(None)
                original_name = get_text(row_values[name_idx])
                if original_name:
                    base_name, new_remarks = split_major_remark_at_first_parenthesis(original_name)
                    code, clean_name = extract_major_code(base_name)
                    if code and not get_text(row_values[code_idx]):
                        row_values[code_idx] = code
                        code_count += 1
                    if new_remarks:
                        row_values[remark_idx] = merge_remark(row_values[remark_idx], new_remarks)
                        remark_count += 1
                    row_values[name_idx] = clean_name
                province = get_text(row_values[province_idx])
                # 原科类只用来推导标准科类；是否同时写进专业备注由 APPEND_RAW_SUBJECT_TO_REMARK 控制。
                raw_subject = get_text(row_values[raw_subject_idx]) if raw_subject_idx is not None else ""
                if APPEND_RAW_SUBJECT_TO_REMARK and raw_subject:
                    row_values[remark_idx] = append_raw_subject_to_remark(
                        row_values[remark_idx], raw_subject
                    )
                elective = get_text(row_values[elective_idx]) if elective_idx is not None else ""
                subject, source = generate_subject(province, raw_subject, elective)
                row_values[subject_idx] = subject
                subject_counter[subject or "空"] += 1
                # 批次/招生类型末尾括号内容（如“本科批(面向福建)”）：
                # 提取出来去重后并入专业备注，并从原字段中去掉括号部分。
                moved_remarks = []
                for field_idx in (batch_idx, atype_idx):
                    stripped, parts = pop_trailing_parentheses(row_values[field_idx])
                    if parts:
                        row_values[field_idx] = stripped
                        moved_remarks.extend(parts)
                if moved_remarks:
                    before_remark = get_text(row_values[remark_idx])
                    row_values[remark_idx] = merge_remark(row_values[remark_idx], moved_remarks)
                    if get_text(row_values[remark_idx]) != before_remark:
                        batch_type_remark_count += 1
                # 专业组名称：把“XX学院/大学 + 数字 + 专业”里的数字提到专业组备注
                if group_name_idx is not None and group_remark_idx is not None:
                    group_name = get_text(row_values[group_name_idx])
                    if group_name:
                        gm = GROUP_CODE_RE.search(group_name)
                        if gm:
                            code_num = gm.group(1)
                            group_parts = [p.strip() for p in
                                           get_text(row_values[group_remark_idx]).split("；") if p.strip()]
                            if code_num not in group_parts:
                                group_parts.append(code_num)
                                row_values[group_remark_idx] = "；".join(group_parts)
                                group_code_extracted += 1
                # 备注里只保留真正的内容片段；纯科类标记（物理类/理/物理/物理组…）剔除
                if DROP_SUBJECT_MARKER_IN_REMARK:
                    before_remark = get_text(row_values[remark_idx])
                    row_values[remark_idx] = drop_subject_markers(before_remark)
                    if get_text(row_values[remark_idx]) != before_remark:
                        subject_mark_removed += 1
                if source == FIELD_ELECTIVE:
                    subject_counter["选科组合兜底"] += 1
                ws_out.append(row_values)
                source_row_by_cleaned_row.append(original_row)
            wb_out.save(temporary_clean)
        finally:
            wb_in.close()

        stats = write_single_table(
            temporary_clean, temporary_final, source_row_by_cleaned_row,
            source_has_professional_tag=tag_was_present,
            missing_input_columns=missing_std_cols,
            auto_added_columns=auto_added_cols,
            keep_report_sheet=keep_report_sheet,
        )
        # 行数校验：总表必须等于清洗有效行，且正常 + 待人工 不重不漏。
        if stats["total_clean_rows"] != kept:
            raise AssertionError(f"总表记录数校验失败：总表 {stats['total_clean_rows']} != 清洗有效 {kept}")
        if stats["normal_rows"] + stats["review_rows"] != kept:
            raise AssertionError(
                f"标注记录数校验失败：正常 {stats['normal_rows']} + 待人工 {stats['review_rows']} != 清洗有效 {kept}"
            )

        # 校验通过后才替换正式输出文件。
        os.replace(temporary_final, output_file)

        print(f"处理完成，原始B数据 {total:,} 行；垃圾数据删除 {deleted:,} 行；清洗有效 {kept:,} 行")
        print(f"单表输出：{stats['total_clean_rows']:,} 行全部保留 —— 正常 {stats['normal_rows']:,} 行 + "
              f"待人工 {stats['review_rows']:,} 行（后者在“人工处理原因”列有值）")
        print(f"提取专业代码 {code_count:,} 行，提取专业备注 {remark_count:,} 行；"
              f"批次/招生类型末尾括号并入备注 {batch_type_remark_count:,} 行；"
              f"剔除纯科类标记 {subject_mark_removed:,} 行")
        print(f"专业组名称提取数字到专业组备注 {group_code_extracted:,} 行")
        if fallback_fill:
            print(f"空列兜底补值 {fallback_fill:,} 个（最低位次<-最低分位次、控制线<-控制分数线）")
        print("清洗输出前16列缺失并补齐的列：", missing_std_cols or "无")
        print("自动补充的列：", auto_added_cols or "无")
        print("科类统计：", dict(subject_counter))
        print("垃圾关键词统计：", dict(keyword_counter))
        print("删除规则统计：", dict(rule_counter))
        print(f"最终总表（一个文件、一张表）：{output_file}")
        print(f"四字段+同字符集：{stats['basic_groups']} 组 / {stats['basic_rows']} 行")
        print(f"五字段+同字符集：{stats['detail_groups']} 组 / {stats['detail_rows']} 行（包含在四字段组中，不重复扣除）")
        print(f"新增字段核验：专业名称含符号 {stats['name_symbol_rows']:,} 行；科类为空 {stats['empty_subject_rows']:,} 行；"
              f"字段异常去重 {stats['field_issue_rows']:,} 行")
        if not stats["label_exists"]:
            if stats.get("label_column_empty"):
                print("[提示] 原B有专业标签列但整列为空：按无标签处理，只进行四字段判重")
            else:
                print("[提示] 原B没有专业标签列：已补充空列，只进行四字段判重；不能按空标签判断五字段重复")
        if stats["missing_char_cols"]:
            print("[提示] B缺少这些原项目字符集字段（按原项目视为全空）：", stats["missing_char_cols"])
        if keep_report_sheet:
            print("同文件附“核查报告”工作表；不需要时把 KEEP_REPORT_SHEET 设为 False")
        print(f"总耗时：{time.time() - start_time:.2f} 秒")
        return output_file
    finally:
        for tmp in (temporary_clean, temporary_final):
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

def main(argv=None):
    """兼容 Jupyter 和终端的启动入口。

    - Jupyter 内直接运行完整脚本：自动忽略 ipykernel 自带的 -f kernel.json 参数，
      使用上方 INPUT_FILE / OUTPUT_FILE 等默认配置。
    - Jupyter 内如需临时传参：main(["--input", "...", "--output", "..."])。
    - 终端直接运行 / 带 --input 等参数：保持原来的 argparse 行为。
    """
    parser = argparse.ArgumentParser(
        description="B文件三步清洗 + 四/五字段同字符集判定；全部数据输出到一张总表，待人工行保留并在“人工处理原因”列标注"
    )
    parser.add_argument("--input", default=INPUT_FILE, help="原始B Excel路径")
    parser.add_argument("--output", default=OUTPUT_FILE, help="总表 Excel 路径（一个文件、一张表）")
    parser.add_argument("--no-report", action="store_true", help="不附加“核查报告”工作表，只输出一张表")

    if argv is None and "ipykernel" in sys.modules:
        # Jupyter 会附加 -f kernel连接文件参数，不能传给 argparse。
        argv = []
    args = parser.parse_args(argv)
    return process_excel_fast(args.input, args.output, keep_report_sheet=not args.no_report)


if __name__ == "__main__":
    main()
