# 17 · Service schema v1.1 · Step 14 签署与 Step 15 实现对照（2026-12-02）

> 性质：**证据（E1）**。Step 14 审查清单 = `02-审查/07-Service-schema-v1.1终极设计审查（Step14）-2026-12-02.md`；合同 = 权威 §4.2.10 + §4.3.5；设计 = `04-设计/09`；实现 @ 本次提交（`b4ae50b` 之后）。
> 本文只记 R1 补校验器的实现与验证、Step 14 签署、Step 15 逐条对照。不改规则、不改产物。

---

## 一、R1：校验器从 42 键补到 57 键

### 改动面

| 文件 | 改动 |
|---|---|
| `malf/service.py` | `PRICE_FIELDS` +4（`broken_guard_price`、`old_final_progress_extreme_price`、`transition_boundary_high/low`）；新增 `ID_FIELDS` 8 键；`validate_wave_position` 补：`symbol` 非空、标识字段 str、`old_direction` 枚举、`break_dt` 日期格式、`small_below_big_high` 仅 `same` 时为 bool、`gap_bars` 非负整数、`ambiguous_intraday_event` bool；成组：守护点 / 进度极值标识与价格同有同无、边界 = max/min 且有线必有边界、旧波段三元组同有同无、出生对同有同无且 `confirmed_wave_id = wave_id`、过渡方向 = 旧波方向（L-T5）、活记录不带过渡追溯 |
| `tests/test_service.py` | +9 例 `TestStep14ValidatorClosure`（共 86 例） |
| `lab/validate_v11_full_history.py` | 全历史逐条重校验（只读） |
| `lab/step15_impl_check.py` | 抽样两层逐对对照（只读） |

schema / service 版本不动（`wave-position-v1.1` / `malf-service-v1.1`），字段、数据一个没变。

### 写测试时抓到的第二个缺口

过渡记录"两条线都在、上下边界为 null"原校验器放行。已补"有线必有边界、无线必无边界"。

### 验证

| 验证 | 做法 | 结果 |
|---|---|---|
| 单元 | `python -m unittest discover -s tests` | **86 例 OK**（77 + 9） |
| 抽样重校验 | 全历史 run 前 400,000 行过新校验器 | 0 违例 |
| 全历史重校验 | `python lab/validate_v11_full_history.py data/processed/o7_v11_full_history_20261201` | **36,743,068 / 36,743,068 条，0 违例**，耗时 37m33s（2,252.9s）；结果 `data/processed/o7_v11_full_history_20261201/step14_revalidation.json` |

---

## 二、R3 / R4：设计稿旁注与勘误（`04-设计/09`）

| 位置 | 改动 |
|---|---|
| §3.1 【取舍】 | → 已裁决（2026-12-01，§六 #1 选乙） |
| §3.2 【取舍】 | → 已裁决（§六 #2 选是） |
| §3.3 【风险】 | → 已裁决（§六 #5 维持） |
| §五 成本行 | 勘误：实测 4h56m / 56.91GB，run `o7_v11_full_history_20261201` |

R2（`bar_dt` 夹具格式维持）、R5（`gap_bars` 恒 null 接受）不动文件。

---

## 三、Step 14 签署

**Step 14 通过（2026-12-02）**。依据：用户 06:44「全按建议，补校验器、写签署，进 Step 15」。合同 57 键 = 权威 §4.3.5 八组 = 设计 §四 = 代码；校验器覆盖 57 键；R1–R5 全部落地。

---

## 四、Step 15：实现与设计逐条对照

| # | 设计 / 合同条款 | 实现位置 | 证据（E1） | 结论 |
|---|---|---|---|---|
| 1 | B1 乙：活记录四字段 `active_guard_*` / `progress_extreme_*`，非活 null | `_small_record` 活分支；`_big_record` 活分支；校验器活必填 / 非活必 null | `test_alive_records_carry_active_guard_and_progress_extreme`；抽样 0 违例 | 一致 |
| 2 | B3 乙：`candidate_count` 0/1/2 + 双候选各 4 字段，删 2 旧标量 | `_apply_candidates`；`WAVE_POSITION_KEYS` | `test_candidates_published_both_ways_and_count_matches`；差集 删 2 / 增 13 / 留 44 | 一致 |
| 3 | 大层候选 = 小层原样，只在大层非活记录；大层活着 `count=0` | `_big_record` 末尾 `_apply_candidates(small_trace["candidates"])`；活分支提前 return | `step15_sample_check.json`：镜像 0 不一致；`big_alive_with_candidates=0`；小不活而大活 45,877 对时小层照发、大层为 0 | 一致 |
| 4 | F6：小活则大同根活（小候选一出生大波段同根出生） | — | 抽样 `pair_small_alive_big_trans=0` | 一致 |
| 5 | A3：大层守护点按当根换位记录取，不回找未来 | `_big_guard_index`、`_big_series` | `test_big_active_guard_is_as_of_bar` | 窗口对、**枢轴位置取反**——Step 16 抓到并修正，见 `18` §一 |
| 6 | A1：大波段死亡后到重生前报过渡并带旧波信息 | `_big_record` 死亡根 + 死亡缺口分支 | `TestBigDeathGapTransition`；抽样过渡六件套 0 缺、边界 0 错 | 一致 |
| 7 | L-T5：过渡区 `direction` = 旧波方向 | 小层 `trace["direction"]`（`core.py` L165）；大层取死波方向 | 抽样 `BAD_trans_dir=0`；校验器已强制 | 一致 |
| 8 | rank：仅活记录；池 = 同级别同方向、死亡日 ≤ 当日；池 < 30 为 null | `_fill_rank`；`malf/percentile.py` `ExpandingPool.seek/before` | `test_pool_below_min_is_none`、`test_seek_equals_incremental_advance`、`test_truncation_replay_ranks_identical`、`test_rank_matches_independent_4333_formula`；E-16 smoke 9,374 点 0 不一致；抽样非活 rank 0 非空、两个分位 0 不成对 | 一致 |
| 9 | `bar_dt` ISO（夹具另两种显式枚举） | `_BAR_DT_RE` | `test_rejects_non_iso_bar_dt`、`test_accepts_synthetic_fixture_bar_dt` | 一致 |
| 10 | `gap_bars` 只作审计，不改结构字段 | `attach_gap_bars` | `test_calendar_audit_does_not_change_structure`；R5 接受全历史产物恒 null | 一致 |
| 11 | `small_below_big_high` 只在 `same` 时有值 | `core.py` `layer_relation` | 抽样 `BAD_rel=0`；校验器已强制 | 一致 |
| 12 | 自然键唯一、ID 确定性 | `write_wave_positions` ordered 模式 | E-16 全历史 ordered writer 0 违例 | 一致 |
| 13 | 校验器强制 57 键 | `validate_wave_position` | 86 例；全历史重校验 **36,743,068 / 36,743,068 条，0 违例**，耗时 37m33s（2,252.9s）；结果 `data/processed/o7_v11_full_history_20261201/step14_revalidation.json` | 一致 |

### 一处措辞（R6，用户 2026-12-02 选甲，已落地）

权威 §4.2.10 字段状态表写"双候选……大小两层同根原样一致，只出现在非活记录"。实测有一种常见情形：**小层已过渡、大层还活着**（抽样 200,000 对里 45,877 对，22.9%）——小层照发候选、大层 `count=0`。实现与设计稿 §3.2 末段一致，但权威这句容易读成"两层任何时候都一样"。

| 选择 | 内容 |
|---|---|
| 甲（**已裁决**） | 在权威该行后补半句"大层活着而小层非活时，小层照发、大层为 0"——已改权威 §4.2.10 L633 |
| 乙 | 不动 |

注：权威 md 改动后，阅读版 / 打印版 html / pdf 均为旧版，Step 17 一并重建核对。

---

## 五、复现三步曲

1. **数据从哪来**：`data/processed/o7_v11_full_history_20261201/wave_positions.jsonl`（36,743,068 行，56.91GB）；抽样 = `head -n 400000`。
2. **跑什么**：
   - `python -m unittest discover -s tests`
   - `python lab/validate_v11_full_history.py data/processed/o7_v11_full_history_20261201`
   - `head -n 400000 data/processed/o7_v11_full_history_20261201/wave_positions.jsonl > <sample>`；`python lab/step15_impl_check.py <sample> data/processed/o7_v11_full_history_20261201/step15_sample_check.json`
3. **该看到**：86 tests OK；全历史 36,743,068 条 0 违例；抽样 `pairs=200000`、`c0=367874 / c1=7154 / c2=24972`、违例全 0、`big_alive_small_nonalive=45877`。数字对不上即代码或产物变了。
