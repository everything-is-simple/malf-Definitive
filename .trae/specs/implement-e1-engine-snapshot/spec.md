# E-1 引擎状态快照（批次二算力工程）Spec

## Why

每日增量更新实测 2.36 小时/天（T-87），根因写在 [lab/incr_update.py](file:///I:/malf-Definitive/lab/incr_update.py) 边界注释里："引擎无状态快照，有新增根的标的需整只回放"——一个交易日约 5,500 只标的有新根，每只从上市首日重放到今天（约 1.435 秒/只）。E-1 给每只标的存一份"算到今天为止"的引擎状态快照，次日只算新添的几根，把引擎耗时从小时级压到分钟级。这是批次二的地基（E-5 分位池增量依赖它）。

同时按用户指示先清理 61GB 重复验证产物（`o7_v13_par4_verify_20261204/wave_positions.jsonl`，已由 T-94 证明与基线逐字节相同，无独立价值）。

## What Changes

- **清理**：删除 `data/processed/o7_v13_par4_verify_20261204/wave_positions.jsonl`（61.37GB）；run 目录内证据文件（run_metadata.json、两份比对/运行日志）保留；TASK-LOG 登记删除记录。
- **malf/core.py**：小层 `_small_run` 与大层 `big_run` 的逐根折叠循环参数化——折叠状态（活波段、枢轴跟踪、守护序列、前根快照、价格窗口等）可导出/注入；**判定逻辑一行不改**；全量回放路径输出不变。
- **malf/service.py**：`build_wave_positions` 增加续算入口（从快照状态 + 新根继续，只产出新根的记录）；现有全量路径行为不变；`SERVICE_VERSION` / `SCHEMA_VERSION` 不动（无字段变更）。
- **新增 malf/snapshot.py**：快照序列化/反序列化；版本捆绑（core_rule / lifespan_rule / pivot_detection / core_event_ordering / price_compare_policy / service_version / schema_version / snapshot 自身版本）；原子写。
- **新增 `data/state/snapshots/` 顶层状态目录**（不是 run 产物、不进 `data/processed/`）：每标的一个 `<symbol>.json` + `snapshot_manifest.json`；按标的原子覆盖更新（幂等）。**注意：这是 `data/` 下新顶层目录，属目录约定新增。**
- **lab/build_service_history.py**：新增 `--snapshots <dir>`，全量跑时顺带生成快照（与 `--workers` 并行兼容）。
- **lab/incr_update.py**：新增 `--snapshots <dir>` 走快照续算；边界校验（末根日期、根数、版本捆绑）任一不符 → 该标的自动回退现有整只回放路径；新股无快照 → 整只回放并新建快照。
- **tests/**：新增随机切分等价性质测试（同一段 K 线：整只回放 vs 前缀→快照→恢复→后缀，必须逐字节相同）；130 项既有测试保持全绿。

## Impact

- Affected code：`malf/core.py`、`malf/service.py`、`malf/snapshot.py`（新）、`lab/build_service_history.py`、`lab/incr_update.py`、`tests/`。
- **不动**：规则条款 P1–P34（规则层已定型，本项是用户排期铁律下的算力工程）、wave_positions 61 键输出字段与语义、权威定义及派生物、`docs/archive/`、README。
- 非目标（明确排除）：E-5 分位池持久化（pass1 建池约 8 分钟/天照旧，E-1 落地后每日总耗时仍含这部分）；E-4 盘整边界收缩（已暂缓）；Python 解释器统一（Python315 vs .venv，待用户另行裁决）。
- 工作流路径：**工程变更路径**（影响分析 → 最小实现 → 相关测试 → 变更记录），不重走 19 步；等价性验收以 T-93/T-94 先例为标准（逐字节比对）。

## ADDED Requirements

### Requirement: R0 验证产物清理与证据保留

系统 SHALL 删除与基线逐字节相同的 61.37GB 验证产物，同时保留 run 目录内全部证据文件，并在 TASK-LOG 登记删除记录（含删除前后磁盘占用）。

#### Scenario: 删除后证据链仍完整
- **WHEN** 删除 `o7_v13_par4_verify_20261204/wave_positions.jsonl`
- **THEN** 该 run 目录仍保留 `run_metadata.json`、`o7_v13_par4_verify.log`、`compare_par4_vs_baseline.log`；T-94 的 30 段 SHA256 记录可继续指查基线产物复核；TASK-LOG 新增条目记录本次删除与释放空间

### Requirement: R1 快照生成（全量跑顺带产出）

`build_service_history.py --snapshots <dir>` SHALL 在全量跑中对每只标的导出"该标的全部历史处理完"时刻的引擎折叠状态，写入 `data/state/snapshots/<symbol>.json`，并维护 `snapshot_manifest.json`（版本捆绑 + 每标的末根日期/根数）。生成 SHALL 与 `--workers N` 并行模式兼容，SHALL 使用原子写（临时文件 + rename）。

#### Scenario: 全量跑生成 5,913 份快照
- **WHEN** 以 `--workers 4 --snapshots data/state/snapshots` 完成全 A 全历史跑
- **THEN** 快照目录含 5,913 个 `<symbol>.json` 与一份 manifest；manifest 版本捆绑与 run_metadata 一致；重启/续跑（--resume）后已生成快照不丢、不重复计算

### Requirement: R2 快照续算与自动回退

`incr_update.py --snapshots <dir>` SHALL 对"有新增根"的标的加载快照、只处理新增根、只写新增根的 delta 记录，并原子更新该标的快照。边界校验 SHALL 覆盖：快照末根日期 == 该标的上轮末根、快照根数 == 输入中该标的前缀根数、版本捆绑与当前引擎一致；任一不符或标的为新股（无快照）SHALL 自动回退到现有整只回放路径并重建快照——**快照只影响速度，永不影响读数正确性**。

#### Scenario: 正常续算
- **WHEN** 某标的快照末根为 2026-11-27，输入新增 11-28 一根
- **THEN** 只处理 1 根、只产出该根的 delta 记录、快照推进到 11-28

#### Scenario: 边界不符自动回退
- **WHEN** 某标的输入历史段被修订（前缀根数与快照不符）或版本捆绑过期
- **THEN** 该标的走整只回放（现有路径），delta 记录与回退原因记入日志/清单；快照重建

### Requirement: R3 等价性合同（逐字节）

快照续算 SHALL 满足：对任意标的与任意切分点，"前缀整跑 → 导出快照 → 恢复 → 续算后缀"产出的后缀记录、事件、快照、trace 与"整只一次跑"完全相同（逐字节/逐字段）。核心重构（core.py 参数化）SHALL 使全量回放路径输出与重构前逐字节相同。既有 130 项测试保持全绿。

#### Scenario: 随机切分性质测试
- **WHEN** 对 ≥10 只真实标的各取 ≥5 个随机切分点做双路对比
- **THEN** 每个切分点双路输出全部相同，0 差异

#### Scenario: 截断输入端到端等价
- **WHEN** 对 ≥20 只标的：截断日全跑+生成快照，再以完整输入跑增量（快照路径 vs 传统整只回放路径）
- **THEN** 两条路径的 delta JSONL 逐字节相同

### Requirement: R4 版本失效

快照 SHALL 携带完整版本捆绑（core_rule / lifespan / pivot_detection / core_event_ordering / price_compare_policy / service_version / schema_version / snapshot_format 版本）；任一版本与当前引擎不一致时快照整体失效（全部标的回退整只回放），失效原因明示。

#### Scenario: 规则版本升级后旧快照拒绝使用
- **WHEN** 未来任何版本号变化（如 E-4 落地导致 core_rule_version 变更）
- **THEN** 快照加载时检测到不匹配，拒绝续算、提示全量重建，不产生任何读数

### Requirement: R5 性能与计时落账

快照续算的引擎段 SHALL 达到：314 只 smoke 与全市场实跑计时落账；验收门禁预定为**引擎段耗时 ≤ 传统路径引擎段的 10%（即 ≥10 倍加速），且全市场引擎段绝对耗时 ≤15 分钟**。pass1 建池（约 8 分钟）不在本项范围（E-5 处理）。计时口径须与 T-87（1.435 秒/只）可比并明示差异。

#### Scenario: 全市场增量引擎段达标
- **WHEN** 以真实增量日数据跑 `incr_update.py --snapshots`
- **THEN** 引擎段（不含 pass1 建池与输入扫描）实测 ≤15 分钟且 ≥10 倍加速，数字与命令落 TASK-LOG（E1 等级）

### Requirement: R6 证据链落账

全部变更 SHALL 按 TASK-LOG 格式登记（含脚本绝对路径、完整命令、run 名、关键数字），设计要点落盘 `docs/04-设计/` 编号文档，TODO 批次二状态同步，提交推送 origin/main。

## MODIFIED Requirements

（无——本项不改任何既有规则条款与输出合同。）

## REMOVED Requirements

（无。）
