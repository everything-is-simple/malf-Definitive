# 07 · Service schema v1.1 终极设计审查清单（Step 14）

> 性质：**审查产物（待用户签署）**。合同文本 = `05-权威/MALF终极权威定义（A股版）.md` §4.2.10 注册表 + §4.3.5 输出表；设计稿 = `04-设计/09-Service-schema-v1.1设计.md`；实现 = `malf/service.py` @ `b4ae50b`。
> 证据等级：键集合、差集、类型、校验器行为均为 E1（做法见 §五）。本文不改规则、不改代码。
> 状态：**未签署**。签署栏见 §四。

---

## 一、三处对账：权威 §4.3.5 ＝ 设计稿 §四 ＝ 代码 `WAVE_POSITION_KEYS`

| 来源 | 键数 | 结果 |
|---|---|---|
| 权威 §4.3.5 八组 | 5+6+17+4+6+3+6+10 = 57 | 与代码逐键相同 |
| 设计稿 §四 | 46 − 2 + 4 + 9 = 57 | 与代码逐键相同 |
| 代码 `WAVE_POSITION_KEYS` | 57 | — |

## 二、变更基线（v1.0 `45d9b6e` → v1.1 `b4ae50b`，集合差 E1）

| 类别 | 数量 | 键 |
|---|---|---|
| 删除 | 2 | `active_candidate_direction`、`active_candidate_guard_pivot_id` |
| 新增 | 13 | B1 四键：`active_guard_pivot_id` `active_guard_price` `progress_extreme_pivot_id` `progress_extreme_price`；B3 九键：`candidate_count` + `up_candidate_{guard_pivot_id,pivot_price,gate_price,void_count}` + `down_candidate_*`×4 |
| 保留 | 44 | 其余；其中 `update_rank` `stagnation_rank` **v1.0 已有但恒 null，v1.1 起可填值**（保留键、填充语义变，不算新增） |
| 核对 | 46 − 2 + 13 = 57 | 成立 |

## 三、57 键逐字段表（类型 = 全历史 run 前 400,000 行实测；"校验"列 = `validate_wave_position` 是否强制）

| # | 组 | 字段 | 类型 | null | 何时非 null / 来源 | 校验 |
|---|---|---|---|---|---|---|
| 1 | 身份 | `symbol` | str | 否 | 调用方 | ✗ |
| 2 | 身份 | `timeframe` | str | 否 | 恒 `D1` | ✓ |
| 3 | 身份 | `bar_dt` | str | 否 | 真实数据 ISO；校验器另接受 `YYYY-NNN` / `dN` 夹具 | ✓ |
| 4 | 身份 | `layer` | small\|big | 否 | 每根两条 | ✓ |
| 5 | 身份 | `wave_id` | str | 是 | 活波段（出生根序号）；未初始化 null | ✓ 活必填 |
| 6 | Core | `system_state` | enum 4 | 否 | uninitialized / up_alive / down_alive / transition | ✓ |
| 7 | Core | `wave_core_state` | alive\|null | 是 | 活记录 `alive` | ✓ |
| 8 | Core | `direction` | UP\|DN\|null | 是 | 小层取 trace，大层取 snap；过渡 = 旧波方向 | ✓ |
| 9 | Core | `old_wave_id` | str | 是 | 过渡、出生根 | ✗ |
| 10 | Core | `old_direction` | UP\|DN\|null | 是 | 同上 | ✗ |
| 11 | Core | `break_dt` | str | 是 | 旧波死亡日 | ✗ |
| 12 | 过渡 | `broken_guard_pivot_id` | str | 是 | 过渡 | ✗ |
| 13 | 过渡 | `broken_guard_price` | int | 是 | 过渡 | ✗ |
| 14 | 过渡 | `old_final_progress_extreme_pivot_id` | str | 是 | 过渡 | ✗ |
| 15 | 过渡 | `old_final_progress_extreme_price` | int | 是 | 过渡 | ✗ |
| 16 | 过渡 | `transition_boundary_high` | int | 是 | = max(15, 13) | ✗ |
| 17 | 过渡 | `transition_boundary_low` | int | 是 | = min(15, 13) | ✗ |
| 18 | 过渡 | `candidate_count` | 0/1/2 | 否 | 恒有 | ✓ |
| 19–22 | 过渡 | `up_candidate_guard_pivot_id` / `pivot_price` / `gate_price` / `void_count` | str / int / int / int | 是 | 非活记录；四键同有同无 | ✓ |
| 23–26 | 过渡 | `down_candidate_*` ×4 | 同上 | 是 | 镜像 | ✓ |
| 27 | 过渡 | `birth_bar_id` | str | 是 | 出生根（大层 = 可知日 `since` 根） | ✗ |
| 28 | 过渡 | `confirmed_wave_id` | str | 是 | 出生根，= `wave_id` | ✗ |
| 29 | 活当根 | `active_guard_pivot_id` | str | 是 | 活记录 | ✓ 活必填 |
| 30 | 活当根 | `active_guard_price` | int ≥ 0 | 是 | 活记录 | ✓ |
| 31 | 活当根 | `progress_extreme_pivot_id` | str | 是 | 活记录 | ✓ 活必填 |
| 32 | 活当根 | `progress_extreme_price` | int ≥ 0 | 是 | 活记录 | ✓ |
| 33 | 统计 | `new_count` | int ≥ 0 | 是 | 活记录 | ✓ |
| 34 | 统计 | `no_new_span` | int ≥ 0 | 是 | 活记录 | ✓ |
| 35 | 统计 | `wave_age` | int ≥ 0 | 是 | 活记录 | ✓ |
| 36 | 统计 | `transition_span` | int ≥ 0 | 是 | 过渡、出生根 | ✓ |
| 37 | 统计 | `update_rank` | float [0,1] | 是 | 活记录且池 ≥ 30；否则 null | ✓ |
| 38 | 统计 | `stagnation_rank` | float [0,1] | 是 | 同上 | ✓ |
| 39 | 出生 | `birth_type` | enum 3 | 是 | 出生根 | ✓ |
| 40 | 出生 | `consolidation_span` | int ≥ 0 | 是 | 出生根 | ✓ |
| 41 | 出生 | `void_count` | int ≥ 0 | 是 | 出生根 | ✓ |
| 42 | 关系 | `hl_count` | int ≥ 0 | 是 | 活记录 | ✓ |
| 43 | 关系 | `phase` | enum 3 | 是 | advance / raised / wait | ✓ |
| 44 | 关系 | `layer_relation` | enum 5 | 否 | same / counter / small_gap / none / small_only | ✓ |
| 45 | 关系 | `small_below_big_high` | bool | 是 | 两层都活时 | ✗ |
| 46 | 关系 | `gap_bars` | int | 是 | 传 calendar 才有；本 run 未传 → 恒 null | ✗ |
| 47 | 关系 | `ambiguous_intraday_event` | bool | 是 | 过渡 | ✗ |
| 48–54 | 版本 | `core_rule_version` … `service_version` 七键 | str | 否 | = 模块常量 | ✓ |
| 55 | 版本 | `schema_version` | str | 否 | `wave-position-v1.1` | ✓ |
| 56 | 版本 | `source_run_id` | str | 否 | 调用方 | ✓ 非空 |
| 57 | 版本 | `run_id` | str | 否 | 调用方 | ✓ 非空 |

校验器强制 **42 键**，**15 键不查**（#1、9–17、27–28、45–47）。

## 四、裁决（用户 2026-12-02 06:44「全按建议」）

| # | 事项 | 裁决 | 落地 |
|---|---|---|---|
| R1 | 15 键校验器不查类型 / 枚举 / 成组 | **甲 补校验器**，不升 schema 版本、不改产物 | `malf/service.py` `validate_wave_position` 补齐；`tests/test_service.py` +9 例（共 86 例）；全历史重校验 `lab/validate_v11_full_history.py`，结果 `07-证据/17` |
| R2 | `bar_dt` 夹具格式 | **甲 维持**显式枚举（真实数据只 ISO） | 不动 |
| R3 | 设计稿三处仍挂"待确认" | **甲 加旁注** | `04-设计/09` §3.1 / §3.2 / §3.3 |
| R4 | 设计稿成本估算 | **甲 加勘误注** | `04-设计/09` §五 成本行 |
| R5 | `gap_bars` 正式产物恒 null | **甲 接受** | 不重跑；权威 4.3.5 已写明 |

补校验器时新发现的缺口（写测试时抓到，原 §三 未列）：**过渡记录两条线都在、上下边界却为 null 也放行**。已一并补上"有线必有边界"。

## 五、复现三步曲

1. **数据从哪来**：`data/processed/o7_v11_full_history_20261201/wave_positions.jsonl` 前 400,000 行（`head -n 400000`，**不要全文 grep**：61GB 文件全文扫描曾把会话内存打崩）；v1.0 键集 `git show 45d9b6e:malf/service.py`。
2. **跑什么**：
   - 键差集：对 `45d9b6e` 与现行 `WAVE_POSITION_KEYS` 做集合差。
   - 抽样类型表：对 400,000 行逐键统计 `type()` 与首个非 null 例。
   - 跨字段一致性：候选数 = 实有；活记录无候选、无 broken；过渡有 broken 且 `direction == old_direction`、边界 = max/min；非活无 rank。
   - 校验器缺口：取一条真实过渡记录，逐项注入脏值（`small_below_big_high='garbage'`、`gap_bars='x'`、`ambiguous_intraday_event=3`、`broken_guard_price=-5`、`old_final_progress_extreme_price=1.5`、`transition_boundary_high='abc'`、`old_direction='XX'`、`break_dt='not-a-date'`、`old_wave_id=123`）。
3. **该看到**：删 2 / 增 13 / 留 44；八组 57；抽样 `BAD_*` 全为 0，`alive_rank_null=6073`（池不足 30）；9 项脏值全部 PASSED（未拦），`wave_core_state='dead'` 被拦。数字对不上即代码或产物变了。
