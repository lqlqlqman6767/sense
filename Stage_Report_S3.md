# Stage Report — S3 关键词组/去引号/泛化

日期：2026-11-05  
阶段：阶段 3（Req 12–16）  
结论：**关键词组、去引号和泛化基础已接入；性别、弱冲突、诊断 CSV、验收案例尚未完成。未进入阶段 4。**

---

## 1. 配置

已按用户确认写入 `remark_tags.json`：

```text
tags=598

groups:
  协同模式：2+2, 4+0
  合作学校：四个“与XX协同培养”标签
  教师专项定向地区：惠来, 潮阳, 揭西, 南澳, 始兴, 南雄

generic: 5+3
gender:
  male: 男
  female: 女
```

备份：

```text
remark_tags_previous_587.json
```

---

## 2. 代码改动

- `config.load_remark_extras`、`REMARK_EXTRAS_RAW`
- `config.validate_config` 增加 groups/generic/gender 基础校验
- `normalizer`：
  - `strip_quotes`
  - `tag_mask` 去引号后匹配
  - `TagExtras`、`get_tag_extras`、`mask_text`
- `resolver`：
  - 按关键词组比较 A/B 标签；同组双方都有且无交集 → 硬冲突
  - 冲突名 `关键词组:<组名>`

---

## 3. 输出结果

陕西 S3：

```text
MATCH=4076
REVIEW=76
UNMATCH=263
```

辽宁 S3：

```text
MATCH=3877
REVIEW=140
UNMATCH=210
```

S3 对比 S2：

```text
陕西变化 0 条
辽宁变化 0 条
```

当前陕西/辽宁数据没有触发新增关键词组冲突。

---

## 4. 测试

```text
1 failed
435 passed
0 errors
```

唯一失败：

```text
test_vec_map::test_property_vec_map_equals_scalar
```

`vec_map` 已知真实回归，按要求保持。

---

## 5. 尚未完成

```text
1. 性别三态与 gender_match 排序
2. weak_items 弱冲突与 REVIEW 分支
3. global_check 弱冲突统计
4. diagnostics.py 关键词组冲突 CSV
5. tests/test_remark_groups.py
6. tests/test_gender.py
7. tests/test_weak_conflict.py
8. tools/acceptance_cases.py --stage 3 韩山案例
9. main.print_stats 弱冲突统计
```

---

## 6. 结论

```text
关键词组 + 去引号 + 泛化：基础完成
性别/弱冲突/诊断/验收：未完成
阶段 3 不能宣称完成
```

需要确认：是否继续补齐性别、弱冲突和韩山验收。
