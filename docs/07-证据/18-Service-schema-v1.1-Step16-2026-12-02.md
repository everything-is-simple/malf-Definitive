# 18 · Service schema v1.1 · Step 16 字段覆盖与 A3 枢轴位置修正（2026-12-02）

> 性质：**证据（E1）**。Step 15 = `17-…-2026-12-02.md`。本文记：57 键 → 测试覆盖映射、补测、Step 16 抓到并修正的 A3 缺陷、影响面。
> 规则不动、schema 不动；改的是 `malf/service.py` 两处取枢轴的参数 + `tests/test_service.py`。

---

## 一、发现：A3 守护枢轴位置取反（价格对、位置错）

| 项 | 内容 |
|---|---|
| 位置 | `malf/service.py` `_big_guard_index`、`_big_series`：`_big_pivot(P, top0, move_i, up)`，`up=True` 时取区间**最大** |
| 后果 | 上涨波段守护枢轴指到"两顶之间**最高**的低点"，下跌镜像指到"最低的高点"；守护**价格**用 `move["g"]`，是对的 |
| 为什么没拦住 | 旧测试 `test_big_active_guard_is_as_of_bar` 从实现导入同一个 `_big_pivot`、同参调用算期望值——自己比自己 |
| 怎么抓到 | Step 16 补测 `test_transition_boundaries_equal_max_min_of_lines`：独立按枢轴位置取价格，对不上 |

### 影响面（修复前产物，独立脚本 `lab/check_big_guard_pivot.py`，只用原始 K 线）

| 产物 | 大层活记录守护枢轴 | 大层死亡根守护枢轴 |
|---|---|---|
| 314 只 smoke `o7_v11_smoke_20261201` | **41.98%** 位置错（135,666 / 323,159） | **35.70%** 位置错（6,254 / 17,516） |
| 全历史 `o7_v11_full_history_20261201`（36,743,068 条） | 同一份代码生成，**同样带缺陷**，待重跑（R7） |

### 修复与验证

| 验证 | 结果 |
|---|---|
| 修复 | 两处改传 `not up`：上涨取区间最低低点、下跌取最高高点 |
| 旧 A3 测试重写为独立算法 | 期望值 = `min/max(range(top0, move_i+1), key=价格)`，并断言该根价格 = `g` |
| 314 只重跑 `o7_v11_smoke_20261202_step16` | 位置错 **0 / 0**；记录数 685,500、分位池规模与原 run 相同 |
| 新旧产物逐字段回归（685,500 条 × 57 键） | 只有三处不同：`run_id`（全部）、大层 `active_guard_pivot_id` 135,666 条、大层 `broken_guard_pivot_id` 6,254 条——**与错的那两个数字一一对应，其余 54 键逐点不变** |
| 单元 | **94 例 OK**（86 + 8） |

---

## 二、57 键 → 测试覆盖：之前与现在

"出现过"不算覆盖；只认**断言过取值**（含 null / 类型），且期望值来自独立算法、原始价格或 Core 账本。

| 组 | 键 | 之前 | 现在（断言取值的测试） |
|---|---|---|---|
| 身份 | `symbol` `timeframe` | 只被构造 | `test_timeframe_locked_to_d1_and_symbol_consistent`（W1 拒、空拒、混标的拒、逐条 = D1） |
| | `bar_dt` `layer` `wave_id` | 已断言 | 不变 |
| Core | `system_state` `wave_core_state` `direction` `old_wave_id` `old_direction` `break_dt` | 已断言 | 不变 |
| 过渡 | `broken_guard_pivot_id` `old_final_progress_extreme_pivot_id/price` `transition_boundary_*` | 只断言非空 | `test_transition_boundaries_equal_max_min_of_lines`：边界 = max/min，`broken_guard_price` = 枢轴位置上的价格 |
| | `broken_guard_price` | 只作脏值 | 同上（正向取值） |
| | `candidate_count` `up/down_candidate_guard_pivot_id` | 已断言 | 不变 |
| | `up/down_candidate_pivot_price` `gate_price` `void_count` | 只断言"有没有" | `test_candidate_prices_match_price_at_pivot_and_gate`：枢轴价 = 该根低 / 高，门禁价 = 盘整以来最高 / 最低，void 为整数 |
| | `birth_bar_id` `confirmed_wave_id` | 已断言 | 不变 |
| 活当根 | `active_guard_pivot_id/price` `progress_extreme_pivot_id/price` | 大层独立重算；小层只断言非空 | 小层补 `test_small_active_guard_and_extreme_match_prices`；大层 A3 测试改为独立算法 |
| 统计 | `new_count` `no_new_span` `wave_age` | 出生根 = 1、P28 | `test_alive_counts_equal_core_snapshots`：两层活记录五个读数逐根 = Core 快照 |
| | `transition_span` | 只作脏值 | `test_transition_span_counts_bars_since_break`：= 当前根 − 死亡根 |
| | `update_rank` `stagnation_rank` | 已断言（seek / 截断重放 / 4.3.3 独立公式） | 不变 |
| 出生 | `birth_type` `consolidation_span` `void_count` | 已断言 | 不变 |
| 关系 | `hl_count` `phase` | 只被构造 | 并入 `test_alive_counts_equal_core_snapshots` |
| | `layer_relation` `small_below_big_high` `gap_bars` | 已断言 | 不变 |
| | `ambiguous_intraday_event` | 完全没测 | `test_ambiguous_intraday_event_matches_core_dead_events`：死亡根 = Core 死亡事件的 `ambig`；其余见 R8 |
| 版本 | 8 个版本键 | 只锁了 `core_rule_version` | `test_every_version_key_is_locked_to_module_registry`：7 键逐个改值必拒；`sample_version` 由调用方定义、非空即可 |
| | `source_run_id` `run_id` | 已断言 | 不变 |

| 档 | 之前 | 现在 |
|---|---|---|
| 有独立断言取值 | 41 | **57** |
| 只作脏值 / 只断言存在 | 10 | 0 |
| 完全没测 | 6 | 0 |

---

## 三、待用户裁决

| # | 事项 | 选择 | 建议 |
|---|---|---|---|
| R7 | 全历史产物带枢轴位置缺陷 | 甲 立即重跑到新 run 目录（约 5 小时，后台；旧 run 保留不删）／乙 暂不重跑，登记缺陷 | **甲**。Step 17 要验"产物 = 合同"，产物本身有错验不了 |
| R8 | `ambiguous_intraday_event` 在非死亡根怎么写：小层过渡期全程带死亡根标志，大层死亡缺口写 False——两层不一致，权威只说"同根推进 + 击穿并存时置真" | 甲 只在死亡根有值、其余 null（两层统一，符合 §4.3.5"未适用字段为 null"）／乙 过渡期全程带旧波死亡根的标志（大层改成和小层一致） | **乙**。过渡记录本来就是"旧波段怎么死的"的完整描述（`break_dt`、守护点、极值、边界都在），歧义标志是死因的一部分；改动也更小。与 R7 同一次重跑带上 |
| R9 | 修复后 `service_version` 要不要升 | 甲 维持 `malf-service-v1.1`，用 `run_id` 区分新旧产物，旧 run 标"有缺陷"／乙 升 `v1.1.1` | **甲**。合同没变、是签署前的缺陷修复；§4.2.10 的升版条件（接口语义 / 发布约定变化）没触发 |

---

## 四、复现三步曲

1. **数据从哪来**：`data/raw/bars.csv`（314 只，342,750 行）；修复前产物 `data/processed/o7_v11_smoke_20261201`；修复后 `data/processed/o7_v11_smoke_20261202_step16`。
2. **跑什么**：
   - `python -m unittest discover -s tests`
   - `python lab/check_big_guard_pivot.py data/raw/bars.csv <任一 wave_positions.jsonl>`
   - `python lab/build_service_history.py data/raw/bars.csv data/processed/<run> --source-run-id bars-314-20261201 --run-id <run>`
3. **该看到**：94 tests OK；修复前 `active_guard_wrong_share=41.98 / broken_guard_wrong_share=35.7`，修复后两者 `0.0`；重跑 `records=685500`，`rank_pool` 小 UP 7,806 / DN 8,403、大 UP 2,230 / DN 2,466。数字对不上即代码或数据变了。
