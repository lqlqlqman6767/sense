# Stage Report — S4 共用检查与 R703

日期：2026-11-06  
阶段：阶段 4（Req 17、19.1–19.3、19.8、21.7）  
结论：**共用检查骨架、唯一对唯一认领骨架和 dry-run 已接入；R703 默认关闭；辽宁/陕西 dry-run 均为 0 对。阶段 4 尚未正式启用。**

---

## 1. 已完成

```text
conflict_check.py
  RELEASE_CLASSES
  PairConflicts
  check_pair / check_pairs
  default_guard
  tests/test_conflict_check.py

unique_claim.py
  ClaimResult
  claim_unique
  K = school_id/province/major_base/subject/collect

config.py
  CLAIM_MODE = "off"
  CLAIM_RELEASE 5 项全 False

main.run_matching
  COMMIT_MODE=dry_run/on 时调用 claim_unique
  dry_run 写 唯一对唯一放行档复核.csv
```

---

## 2. dry-run 结果

### 陕西

```text
[R703认领] 可认领 0 对
```

### 辽宁

```text
[R703认领] 可认领 0 对
```

输出：

```text
output/唯一对唯一放行档复核.csv
```

当前两省都没有可认领的唯一对唯一记录。

---

## 3. 测试

```text
tests/test_main_smoke.py
9 passed

tests/test_conflict_check.py
2 passed
```

阶段 3 全量基线：

```text
1 failed
439 passed
```

唯一失败仍是 `vec_map` NUL 真实回归。

---

## 4. 尚未完成

```text
1. R703 正式认领（写入 final）
2. --claim-mode / --claim-dry-run CLI
3. 放行档 30–50 条人工抽检
4. 辽宁/陕西 dry-run 的 pre/post 差异清单
5. R703 认领后的唯一性落地检查
```

---

## 5. 结论

```text
共用检查：骨架完成
R703：dry-run 完成，正式认领未开启
dry-run 可认领：陕西 0，辽宁 0
阶段 4：未关闭
```

在用户确认放行档前，不开启任何 R703 放行开关。
