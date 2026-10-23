# 招生计划匹配系统

将招生计划 A 表与官网 B 表按“院校名称 + 生源地 + 专业名称主体”进行匹配，并输出匹配结果、复核结果和备注关键词诊断。

## 输入地址

只需要修改 `config.py`：

```python
INPUT_A = resolve_path("data/2026年全国招生计划合并-0915.csv")
INPUT_B = resolve_path("data/江西清洗结果.xlsx")
INPUT_A_ENCODING = "utf-8-sig"
SHEET_B = 0
```

`INPUT_A` 支持 `.csv` / `.xlsx`，`INPUT_B` 支持 `.xlsx`。

## A 表字段

| 标准字段 | 新表列名 |
|---|---|
| 院校 | 院校名称 |
| 生源地 | 生源地 |
| 批次 | 批次 |
| 科类 | 科类 |
| 专业组 | 专业组代码 |
| 专业代码 | 专业代码 |
| 专业名称 | 专业名称 |
| 专业备注 | 专业备注 |

A 表输出还会补齐五个展示列：

- `最低一年录取人数` = `录取人数`
- `最近一年录取人数` = `录取人数`
- `最近一年最低分` = `最低分`
- `最近一年最低位次` = `最低位次`
- `最近一年最高分` = `最高分`
- `最近一年最高位次` = `最高位次`

## B 表字段

| 标准字段 | 新表列名 |
|---|---|
| 院校 | 院校 |
| 省份 | 省份 |
| 科类 | 科类 |
| 批次 | 批次 |
| 专业组 | 专业组代码 |
| 专业代码 | 专业代码 |
| 专业名称 | 专业名称 |
| 专业备注 | 专业备注 |
| 层次 | 层次 |
| 数据颗粒度 | 数据颗粒度 |

## 运行

```powershell
cd C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC
python main.py
```

输出：

```text
output/匹配结果.xlsx
ASHEET / BSHEET / 匹配表
```

## 注意

- `data/*.xlsx`、`data/*.csv`、`output/` 默认不提交 Git；仅保留 `data/批次.csv` 作为批次配置。
- 批次映射配置文件：`data/批次.csv`。
- 备注关键词配置：`remark_tags.json`。
