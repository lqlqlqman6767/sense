import sys
import traceback
import pandas as pd
from tqdm import tqdm
from openpyxl import load_workbook
import xlsxwriter

FILE_A = r"C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC\output\26招生计划打标版.xlsx\2026年全国招生计划合并-0915_eric.xlsx"
FILE_B = r"C:\Users\kaopuai\Documents\WXWork\1688857750840631\Cache\File\2026-11\提前批批次名称.xlsx"
OUTPUT = r"C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC\data\A_匹配结果.xlsx"
CHUNK = 100_000
SEP = "、"   # 多值合并分隔符（同一主键多条批次类型时）

# A 表列名
COL_A_PROV = "生源地"
COL_A_SUBJECT = "科类"
COL_A_BATCH = "批次"

# B 表列名
COL_B_PROV = "省份"
COL_B_SUBJECT = "科类"
COL_B_BATCH = "批次"
COL_B_BATCH_TYPE = "批次类型"

OUT_COL = "批次类型"


def log(msg):
    print(f"[INFO] {msg}", flush=True)


def clean_str_series(s):
    return s.fillna("").astype(str).str.strip()


def read_b():
    log("读取 B 表 ...")
    df_b = pd.read_excel(FILE_B, dtype=str)
    df_b.columns = [str(c).strip() for c in df_b.columns]
    need = [COL_B_PROV, COL_B_SUBJECT, COL_B_BATCH, COL_B_BATCH_TYPE]
    missing = [c for c in need if c not in df_b.columns]
    if missing:
        raise ValueError(f"B表缺少列: {missing}，实际列: {list(df_b.columns)}")
    for c in need:
        df_b[c] = clean_str_series(df_b[c])
    log(f"B 表 {len(df_b)} 行")
    return df_b


def build_map(df_b):
    log("构建查找字典 ...")
    # 键：省份 + 科类 + 批次 → 批次类型（多值去重合并）
    b = df_b[df_b[COL_B_BATCH_TYPE] != ""]
    mp = (
        b.groupby([COL_B_PROV, COL_B_SUBJECT, COL_B_BATCH], sort=False)[COL_B_BATCH_TYPE]
         .apply(lambda s: SEP.join(dict.fromkeys(x for x in s if x)))
         .to_dict()
    )
    log(f"字典 {len(mp)} 键")
    return mp


def process():
    mp = build_map(read_b())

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

    i_prov = col_idx(COL_A_PROV)
    i_subject = col_idx(COL_A_SUBJECT)
    i_batch = col_idx(COL_A_BATCH)

    # 输出列：批次类型 插在 批次 右边第一列
    out_header = header[:i_batch + 1] + [OUT_COL] + header[i_batch + 1:]

    log("写入输出文件（流式）...")
    workbook = xlsxwriter.Workbook(OUTPUT, {"constant_memory": True})
    worksheet = workbook.add_worksheet()
    worksheet.set_column(0, len(out_header) - 1, 15)
    worksheet.write_row(0, 0, out_header)

    r = 1
    buf = []
    matched = 0
    pbar = tqdm(total=n_rows, desc="匹配进度", unit="行", file=sys.stdout)

    for row in rows_iter:
        prov = str(row[i_prov] or "").strip()
        subject = str(row[i_subject] or "").strip()
        batch = str(row[i_batch] or "").strip()

        batch_type = mp.get((prov, subject, batch), "")

        out_row = list(row[:i_batch + 1]) + [batch_type] + list(row[i_batch + 1:])
        out_row = ["" if v is None else v for v in out_row]
        buf.append(out_row)
        if batch_type:
            matched += 1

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
    log(f"完成：{r-1} 行，命中 {matched} 行，输出 {OUTPUT}")


if __name__ == "__main__":
    try:
        process()
    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr, flush=True)
        traceback.print_exc()
        sys.exit(1)