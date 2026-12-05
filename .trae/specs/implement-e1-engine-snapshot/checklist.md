# Checklist（验收态 · 2026-12-05 收尾核对）

> 核对方式：逐条对 TASK-LOG（T-95–T-99）、run 目录产物、`git status` 与测试输出。证据等级 E1。

- [x] R0：61GB 验证产物已删除，run 目录证据文件（metadata + 两份日志）保留，TASK-LOG 已登记删除与释放空间
  - T-95：删除 `o7_v13_par4_verify_20261204/wave_positions.jsonl` 61.37GB，释放 59.9GB（I 盘 196.6→256.5GB）；目录余 `run_metadata.json` + 两份日志。

- [x] R1：全量跑 `--snapshots` 生成 5,913 份快照 + manifest，与 `--workers 4` 兼容，`--resume` 不重算快照，写入为原子写
  - T-98：`--workers 4 --snapshots data/state/snapshots` → **5,913 份 / 26MB**，`snapshot_manifest.json` 5,913 条，版本捆绑与 run metadata 一致。
  - 原子写：`snapshot.write_snapshot` / `write_manifest` 均 tmp + `os.replace`（`malf/snapshot.py:62,102`）。
  - `--resume`：pass2 从 `pass2_checkpoint.json` 的 `next_index` 起跑，已处理标的直接跳过；manifest 条目从盘上扫描补齐（`build_service_history.py:364-375`）。

- [x] R2：`incr_update --snapshots` 只处理新根；新股/边界不符/版本失效自动回退整只回放并重建快照，回退原因可见
  - T-99：`lab/e1_fallback_check.py --symbols 10` 人为破坏 4 只快照 → **回退计数 `{no_snapshot:1, boundary:2, version:1, error:0}` 与预期逐项相符**；回退后 delta 与全量路径 **SHA256 相同**（25,274,655 字节）；4 只快照全部重建（版本、根数、末根三项归位）。`VERDICT=PASS`。
  - 新股走 `new_symbols` 分支整只建；`error` 类（续算内 `ValueError`）由 `try/except` 兜底回放，实跑未触发（T-99 未覆盖，登记为未触发类）。
  - 回退原因输出：`snapshot fallback={...}` 到 stdout，并写入 `delta_metadata.json.extra.snapshot_fallback`。

- [x] R3-单测：随机切分性质测试（≥10 只 × ≥5 切点）双路 0 差异；出生/死亡/过渡/盘整成立根等边界切点全过
  - T-97：`lab/e1_equiv_check.py` → 10 只 × 12 切点 = **120 切点 0 差异**（含事件根切点与 1 根后缀）。
  - `tests/test_snapshot_equiv.py` 8 例（随机切分 / 事件边界 / 1 根后缀 / 盘上往返 / 版本 / 边界 / 无新根 / 真实标的三只 × 3 切点）。

- [x] R3-重构回归：core.py 重构后 10 只样本全量输出与重构前逐字节相同；130+ 项测试全绿
  - T-96：`lab/e1_ref_capture.py` 重构前后各跑一次，10 只 events/snaps/trace/records **SHA256 全部相同**（`SHA256_IDENTICAL`）。
  - **138 项测试全绿**（原 130 + 新增 8）。

- [x] R3-端到端：≥20 只截断输入双路（快照路径 vs 传统路径）delta JSONL 逐字节相同
  - T-97：20 只 delta 48,441,928 字节 SHA256 相同（11.99x）；314 只 delta 701,011,670 字节 SHA256 相同（12.0x）；回退 0。

- [x] R4：快照携带完整版本捆绑；任一版本不匹配时拒绝续算并明示，不产出任何读数
  - 版本捆绑 8 键（7 个 `VERSION_KEYS` + `snapshot_format=e1-v1`），写入每份快照与 manifest。
  - `build_wave_positions_resume` 版本不符 → `ValueError`（`test_version_mismatch_raises`）；`incr_update` 侧归 `version` 回退、**不采用快照任何折叠态**，读数改由整只回放产出（读数本身不受影响，符合"快照只影响速度"）。
  - `incr_update` 另设上轮 `service_version` 门禁，不符直接 `SystemExit` 要求全量重建（`incr_update.py:347`）。

- [x] R5：全市场增量引擎段实测 ≤15 分钟且 ≥10 倍加速；计时口径与 T-87 可比并明示差异；数字带命令落 TASK-LOG（E1）
  - T-98：引擎段 **225.509s（3.76 分钟）**；对 4 worker 基线 pass2 3,225s = **14.3x**（单进程 50 只样本外推 17.1x）。
  - 口径差异已登记：本次用**合成次日根**（2026-11-30，O=H=L=C=末根收盘）计时，因当日无 11-28 之后真实数据；合成根读数无市场含义。与 T-87 的差别（T-87 为单进程全量 pass2 计时，本次为 4 worker 基线对照）已写明。

- [x] R6：设计文档落盘 docs/04-设计/；TASK-LOG/TODO/交接文件更新；全部提交推送 origin/main
  - `docs/04-设计/15-E1引擎状态快照设计-2026-12-05.md`（含 §八 施工修订 5 条）；TASK-LOG T-95–T-99；TODO 批次二 E-1 打勾；交接 `docs/07-证据/23-2026-12-05交接-E1落地完成.md`；提交推送 origin/main。

- [x] 禁区核查：P1–P34 规则、wave_positions 61 键字段与语义、权威文档、archive、README 均未被改动
  - `git status --short docs/05-权威 docs/archive README.md` → 空。
  - `SERVICE_VERSION` / `SCHEMA_VERSION` / `WAVE_POSITION_KEYS` 未改：`tests/test_service.py:315` 仍断言 61 键并通过；`verify_incr` 61 键 0 违例。
  - 判定逻辑未改：core.py 仅加 `start/init/return_state/prices` 参数与 `range(start, n)` 起点，判定语句零改动（T-96 逐字节回归为证）。
