# 09 · Service schema v1.1 设计（B1 + 候选完整字段/B3 + rank 注入）

> 性质：**设计稿（Step 10 优化设计）**，不动规则、不动代码。依据 `docs/00-流程/00-固定工作流与证据链规范.md`。
> 范围：O7 Service 合同三项待补一次并入 `wave-position-v1.1`，**一次施工、一次测试、一次全历史重跑**。
> 状态：**已签署（2026-12-01 19:50，用户「照推荐」，§六 五点全按推荐）**；Step 11–13 施工与验证记录见 `07-证据/16-Service-schema-v1.1施工与验证-2026-12-01.md`。
> 施工中新发现 A3（已随 B1 修正）：大层活波段 / 过渡记录的守护枢轴此前用波段最终守护价回找，守护点上移过的波段前段位置全错（314 只 323,159 根大层活记录错 323,048 根，价格错 55%）。

---

## 一、为什么要打包

| 项 | 动什么 | 单独做的代价 |
|---|---|---|
| B1 守护点价格 | schema | 全历史重跑 ~2h |
| 候选完整字段 + B3 双候选 | schema | 全历史重跑 ~2h |
| rank 注入 | schema + runner | 全历史重跑 ~2h + 分位计算 |

三项都改同一份 schema。分开做 = 重跑三次；打包 = 重跑一次。打比方：三家装修队改同一张水电图，合成一张改一次。

---

## 二、现状事实（E1）

| # | 事实 | 证据 |
|---|---|---|
| F1 | 活波段**没有**守护点价格字段；活波段的守护枢轴被塞在 `active_candidate_guard_pivot_id` 里（字段名说的是"候选"，装的是"活波段守护点"） | `malf/service.py` L298–300、L250–254 |
| F2 | 活波段的进度极值（当前最高/最低）无字段 | 权威 md L627 自标"未交付" |
| F3 | 过渡区候选：小层只发 1 个（枢轴最新者，并列取 UP）；大层**不发**（恒 null） | `service.py` L183–187；`_big_record` 过渡分支无候选赋值 |
| F4 | 314 只 95,771 根过渡 K 线：0 个候选 50.9%、1 个 12.7%、**2 个 36.4%**（34,827 根） | `data/processed/b3_dual_candidate_20261201/b3_probe.json` |
| F5 | 单候选字段猜下一支出生方向：现行 51.0%、"反向优先" 48.7%、抛硬币 50% | 同上 |
| F6 | 大波段出生与小波段出生同一根（`big is None` 时任何小波段出生即生大波段） | `malf/core.py` `big_run` L240–244 |
| F7 | 分位公式、池口径、时点纪律已签且已实现（`ExpandingPool`，`MIN_POOL=30`），只是没接进 Service | `malf/percentile.py`；权威 md 4.3.3 |
| F8 | `active_candidate_guard_pivot_id` 在观察手册零引用，仓外无消费者 | `grep` docs/06-观察 0 命中 |

---

## 三、方案

### 3.1 B1：活波段三条线

| 方案 | 内容 | 评价 |
|---|---|---|
| 甲 最小 | 只加 `active_guard_price` | 守护枢轴仍寄存在"候选"字段里，名实不符留着 |
| **乙 正名（推荐）** | 加 `active_guard_pivot_id` + `active_guard_price` + `progress_extreme_pivot_id` + `progress_extreme_price`；活波段不再写 `active_candidate_*` | 名实相符；顺手闭合 md L627 的进度极值待补；F8 证明无下游成本 |

【取舍｜已裁决（2026-12-01，§六 #1 选乙）】乙把活波段上的 `active_candidate_guard_pivot_id` 置回 null，是**语义修正**（该字段本该只属过渡区）。无消费者，不另做兼容层。（旁注 2026-12-02，Step 14 R3）

### 3.2 候选完整字段 + B3 双候选

| 方案 | 内容 | 评价 |
|---|---|---|
| 甲 保留单候选 + 补齐 3 字段 | 仍只发 1 个 | F5：发的是硬币 |
| **乙 双候选平铺（推荐）** | `up_candidate_*` / `down_candidate_*` 各 4 字段 + `candidate_count`；删 `active_candidate_guard_pivot_id` / `active_candidate_direction` | 不再藏硬币；CandidateGuard 五字段（direction 由前缀表达）全部进 schema |
| 丙 嵌套对象 `candidates: [...]` | JSON 数组 | JSONL 每行结构不定长，DuckDB/表格消费要二次展开；违背 md"不另建第二个独立结构"的平铺惯例 |

推荐乙的字段表（过渡记录，大小两层同构）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `candidate_count` | int 0/1/2 | 本根有几个候选，便于筛 |
| `up_candidate_guard_pivot_id` | str/null | 候选盘整低点 ID |
| `up_candidate_pivot_price` | int/null | §5.2 整数比较域 |
| `up_candidate_gate_price` | int/null | 盘整高值 |
| `up_candidate_void_count` | int/null | 作废重来次数 |
| `down_candidate_*` ×4 | 同上镜像 | 候选盘整高点 / 盘整低值 |

**大层候选 = 小层候选原样**（同 `pivot_id`、同门禁），只出现在大层非活记录（过渡 / 未初始化）上；大层活着时 `candidate_count = 0`（大波段已存在，小候选出生不会再生出大波段）。依据 F6：小候选一出生，大波段必在同一根出生，所以大层不需要另一套候选。

【取舍｜已裁决（2026-12-01，§六 #2 选是）】删除两个旧标量属破坏性变更；因 F8 无消费者，不保留兼容字段。（旁注 2026-12-02，Step 14 R3）

### 3.3 rank 注入

| 方案 | 做法 | 评价 |
|---|---|---|
| **甲 两遍跑 + `ExpandingPool.seek`（推荐）** | 第 1 遍只跑 Core 收全市场已死波段建池；第 2 遍产记录时对活波段查分位；给 `ExpandingPool` 加 `seek(date)`（每只标的起始日重建前缀有序表） | 复用已签分位语义，零新算法；估算 +15 分钟 |
| 乙 离线扫描（树状数组） | 全部查询按日期全局排序后扫描 | 快，但新算法、新代码量大，验证面大 |
| 丙 后处理改写 JSONL | 先出 JSONL 再流式回填 | 47.9GB 读一遍写一遍，且两处产物易失同步 |

填充规则（全部继承 4.3.3，无新规则）：

| 记录状态 | `update_rank` | `stagnation_rank` |
|---|---|---|
| 活波段 | 当前 `new_count` 在池内"最终只数"的排位 | 当前 `no_new_span` 在池内"临终未推进"的排位 |
| 池 < 30 | null | null |
| 过渡 / 未初始化 | null | null |

池：全市场、同级别、同方向、死亡日 ≤ 当日（含当日跨股）。

【风险｜已裁决（2026-12-01，§六 #5 维持）】池含标的自己的已死波段（与 `python -m malf` 现行口径一致，4.3.3 未排除自身）。（旁注 2026-12-02，Step 14 R3）

---

## 四、版本与施工

| 项 | 变更 |
|---|---|
| `schema_version` | `wave-position-v1.0` → `wave-position-v1.1` |
| `service_version` | `malf-service-v1.0` → `malf-service-v1.1` |
| 规则版本（core / lifespan / pivot / ordering / price） | **不变**（不动规则） |
| 施工面 | `malf/service.py`（字段 + 记录组装）、`malf/percentile.py`（`seek`）、`lab/build_service_history.py`（两遍跑）、`tests/`、权威 md §4.2.5 / §4.2.10 表 |

字段数：46 → 46 − 2（删旧标量）+ 4（B1）+ 9（候选）= **57**。

---

## 五、验证设计（Step 12–13 口径，预先写死）

| 验证 | 做法 | 通过标准 |
|---|---|---|
| 单元 | 双候选/单候选/零候选、活波段守护点、`seek` 与 `before` 等价、池不足 30 | 全绿 |
| 截断重放 | 任取 20 只，截到某日重跑 | 分位与全量逐点相同（时点纪律） |
| 对照 | 314 只：Service 的 `update_rank` vs `python -m malf` 采样点分位 | 逐点相同 |
| 硬币归零 | 双候选根两个方向各发各的 | `candidate_count=2` 时两套字段均非 null |
| 全历史 | 18,371,534 根 × 2 层 | 记录数分毫不差、校验器 0 违例、metadata 与 manifest 一致 |
| 成本 | 估算 | 全历史 ~2.5h、~52GB（当前余 278GB）。**勘误（2026-12-02，Step 14 R4）**：实测 4h56m（第 1 遍 585s + 第 2 遍 17,301s）、56.91GB，run `o7_v11_full_history_20261201`；上列为施工前估算，引用一律用实测值 |

---

## 六、裁决点

| # | 问题 | 推荐 |
|---|---|---|
| 1 | B1 选甲（只加价格）还是乙（正名四字段）？ | 乙 |
| 2 | 候选选平铺双候选并删旧标量？ | 是 |
| 3 | 大层候选 = 小层原样？ | 是 |
| 4 | rank 注入用 `seek` 两遍跑？ | 甲 |
| 5 | 池含标的自身已死波段（现行口径）？ | 维持 |

---

## 七、复现三步曲（§二 事实）

1. **数据从哪来**：`data/raw/bars.csv`（314 只，2020–2024，342,750 行）；代码 `malf/service.py` @ `45d9b6e`。
2. **跑什么**：`python .workbuddy/tmp/b3_dual_candidate_probe.py`
3. **该看到**：`transition_bars=95771`、`cands_2=34827`、`code_same=19272`、`rules_disagree_bars=19272`、`hit.code_hit=17537`、`hit.opus_hit=16722`、`hit.answered=34356`。数字对不上即数据或代码版本变了，另立 run 重测。
