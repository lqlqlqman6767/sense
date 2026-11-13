import os
import sys
import traceback
import pandas as pd
from tqdm import tqdm
from openpyxl import load_workbook
import xlsxwriter

FILE_A = r"C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC\output\26招生计划打标版.xlsx\2026年全国招生计划合并-0915_eric.xlsx"
FILE_B = r"C:\Users\kaopuai\Documents\WXWork\1688857750840631\Cache\File\2026-11\本-专科-高职本科_专业目录_0320(0430更新)_含非标专业.xlsx"
OUTPUT = r"C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC\data\A_匹配结果.xlsx"
CHUNK = 100_000
SEP = "、"

COL_A_LEVEL = "专业层次"
COL_A_NAME  = "专业名称"
COL_B_LEVEL = "专业层次"
COL_B_NAME  = "专业名称"
COL_B_CLASS = "专业类"
COL_B_CODE  = "国标代码"
COL_B_CLASS_CODE = "国标类代码"


def log(msg):
    print(f"[INFO] {msg}", flush=True)


def clean_str_series(s):
    return s.fillna("").astype(str).str.strip()


def read_b():
    log("读取 B 表 ...")
    df_b = pd.read_excel(FILE_B, dtype=str)
    df_b.columns = [str(c).strip() for c in df_b.columns]
    need = [COL_B_LEVEL, COL_B_NAME, COL_B_CLASS, COL_B_CODE, COL_B_CLASS_CODE]
    missing = [c for c in need if c not in df_b.columns]
    if missing:
        raise ValueError(f"B表缺少列: {missing}，实际列: {list(df_b.columns)}")
    for c in need:
        df_b[c] = clean_str_series(df_b[c])
    log(f"B 表 {len(df_b)} 行")
    return df_b


def build_maps(df_b):
    log("构建查找字典 ...")

    # 字典1：专业层次 + 专业名称（非空）→ 国标代码（多码合并）
    b1 = df_b[df_b[COL_B_NAME] != ""]
    map1 = (
        b1.groupby([COL_B_LEVEL, COL_B_NAME], sort=False)[COL_B_CODE]
          .apply(lambda s: SEP.join(dict.fromkeys(x for x in s if x)))
          .to_dict()
    )

    # 字典2：专业层次 + 专业类（非空）→ 国标类代码优先，空则国标代码（多码合并）
    # 注意：这里不再要求“专业名称为空”，B表所有专业类非空的行都参与建键
    b2 = df_b[df_b[COL_B_CLASS] != ""].copy()
    b2["兜底码"] = b2[COL_B_CLASS_CODE].where(b2[COL_B_CLASS_CODE] != "", b2[COL_B_CODE])
    map2 = (
        b2.groupby([COL_B_LEVEL, COL_B_CLASS], sort=False)["兜底码"]
          .apply(lambda s: SEP.join(dict.fromkeys(x for x in s if x)))
          .to_dict()
    )

    log(f"字典1（名称→国标代码）{len(map1)} 键，字典2（专业类→国标类代码）{len(map2)} 键")
    return map1, map2


def process():
    map1, map2 = build_maps(read_b())

    log("打开 A 表（只读流式）...")
    wb_a = load_workbook(FILE_A, read_only=True, data_only=True)
    ws_a = wb_a.active
    rows_iter = ws_a.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows_iter)]
    n_rows = ws_a.max_row - 1
    log(f"A 表表头: {header}，数据约 {n_rows} 行")

    def col_idx(name):
        if name not in header:
            raise ValueError(f"A表缺少列 '{name}'，实际列: {header}")
        return header.index(name)

    i_level, i_name = col_idx(COL_A_LEVEL), col_idx(COL_A_NAME)

    # 国标代码插在专业名称右边第一列
    out_header = header[:i_name + 1] + ["国标代码"] + header[i_name + 1:]

    log("写入输出文件（流式）...")
    workbook = xlsxwriter.Workbook(OUTPUT, {"constant_memory": True})
    worksheet = workbook.add_worksheet()
    worksheet.set_column(0, len(out_header) - 1, 15)
    worksheet.write_row(0, 0, out_header)

    r = 1
    buf = []
    matched = 0
    matched_by_class = 0
    pbar = tqdm(total=n_rows, desc="匹配进度", unit="行", file=sys.stdout)

    for row in rows_iter:
        level = str(row[i_level] or "").strip()
        name = str(row[i_name] or "").strip()

        # 第一优先：A表专业名称 匹配 B表专业名称 → 国标代码
        code = map1.get((level, name))

        # 第二优先：A表专业名称 当作专业类 匹配 B表专业类 → 国标类代码
        if code is None:
            code = map2.get((level, name))
            if code is not None:
                matched_by_class += 1

        if code is None:
            code = ""
        else:
            matched += 1

        out_row = list(row[:i_name + 1]) + [code] + list(row[i_name + 1:])
        out_row = ["" if v is None else v for v in out_row]
        buf.append(out_row)

        if len(buf) >= CHUNK:
            for vals in buf:
                worksheet.write_row(r, 0, vals)
                r += 1
            pbar.update(len(buf))
            buf.clear()

    if buf:
        for vals in buf:
            worksheet.write_row(r, 0, vals)
            r += 1
        pbar.update(len(buf))
    pbar.close()

    workbook.close()
    wb_a.close()
    log(f"完成：{r-1} 行，总命中 {matched} 行（其中按专业类兜底命中 {matched_by_class} 行），输出 {OUTPUT}")


if __name__ == "__main__":
    try:
        process()
    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr, flush=True)
        traceback.print_exc()
        sys.exit(1)