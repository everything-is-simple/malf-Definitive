# Tasks

- [x] Task 0: 清理 61GB 验证产物
  - [x] 删除 `data/processed/o7_v13_par4_verify_20261204/wave_positions.jsonl`（61.37GB），保留 run 目录内 run_metadata.json 与两份日志
  - [x] TASK-LOG 登记 T-95：删除记录 + 释放空间数字 + 证据保留说明

- [x] Task 1: 状态盘点与设计落盘（影响分析）
  - [x] 穷举 core.py `_small_run` 折叠状态（state/up/dn/d/last_dir/last_ext/last_dead/前根 no_new_span/价格窗口 2*frac_k+1 根）
  - [x] 穷举 big_run 与 big_snaps 折叠状态（big/tops/pend/maxtop/k、SW 尾部、活波段 fold 变量 ext/cnt/span/last_new/last_hl/mi）
  - [x] 穷举 service.py 逐 bar 记录生成依赖的历史上下文（births/deaths、_big_series、_big_previous、guard/ext 序列、cum_gap 的 cg[出生根]、rank 池 seek 位置）
  - [x] 快照 JSON 结构定稿（版本捆绑、边界信息、状态字段）→ 设计记录落盘 `docs/04-设计/15-E1引擎状态快照设计-2026-12-05.md`

- [x] Task 2: core.py 参数化重构（判定零改动）
  - [x] 小层折叠循环支持注入初始状态 + 起始下标，并可导出终态；`small_run` / `small_run_trace` 保持既有签名与输出（另加 prices 复用）
  - [x] 大层同理（big_run 状态可注入/导出，big_snaps/_big_series 折叠状态可续）
  - [x] 回归门禁：10 只样本（T-93 同批）重构前后事件/快照/trace/记录逐字节相同（SHA256）；138 项测试全绿

- [x] Task 3: service.py 续算入口
  - [x] `build_wave_positions(collect_snapshot=)` + `build_wave_positions_resume(...)`，只产出新根记录；全量路径不变
  - [x] 新根记录的 61 键逐字段与全量路径一致（含 v1.3 新字段与 gap_bars、rank 注入）
  - [x] 138 项测试全绿 + 新增续算等价单测（`tests/test_snapshot_equiv.py` 8 例）

- [x] Task 4: malf/snapshot.py 快照序列化
  - [x] 状态对象 ↔ JSON 序列化/反序列化（不用 pickle）；`snapshot_format=e1-v1`
  - [x] snapshot_manifest.json：版本捆绑 + 每标的末根日期/根数；原子写；损坏/缺文件按"无快照"处理
  - [x] 单测：round-trip（导出→恢复→继续 == 一次跑完；含盘上原子写/读）

- [x] Task 5: build_service_history.py 快照生成
  - [x] `--snapshots <dir>`：每标的处理完即写快照（原子写）；与 `--workers` 并行兼容；`--resume` 时扫描已生成条目
  - [x] 314 只 smoke：快照生成 + manifest 校验通过（`lab/e1_e2e_check.py --symbols 314`）

- [x] Task 6: incr_update.py 快照续算路径
  - [x] `--snapshots <dir>`：加载快照→只算新根→写 delta→原子更新快照；回退事件分四类计数（no_snapshot/boundary/version/error）
  - [x] 回退路径复用现有整只回放；`--no-rank` / `--resume` / `--limit` 兼容；快照末根必须等于上轮末根（防重发）
  - [x] 20 只 + 314 只样本：截断输入双路对比（快照路径 vs 传统路径 delta JSONL 逐字节相同）

- [x] Task 7: 等价性质测试套件
  - [x] 随机切分测试：10 只真实标的 × 12 切点 = 120 切点，双路输出 0 差异（`lab/e1_equiv_check.py`）
  - [x] 边界用例：切在出生根/死亡根/守护确认根上；1 根新数据；活波段跨边界（tests + 证据脚本）
  - [x] 全套 138 项测试全绿

- [x] Task 8: 314 只 smoke + 全市场快照生产与计时
  - [x] 314 只 smoke（快照生成 → 人为截断增量 → 续算 → 双路对比，delta 701,011,670 字节逐字节相同）
  - [x] 全市场：`--workers 4 --snapshots` 完成 run `o7_v13_e1_20261205`（36,743,068 条 / 5,913 只 / 5,913 份快照 / 26MB；与基线 30/30 段 SHA256 全等）
  - [x] 全市场增量计时：引擎段 225.509s（3.76 分钟）≤15 分钟；对 4 worker 基线 pass2 3,225s = 14.3x ≥10x；verify_incr 11 项全 PASS

- [x] Task 9: 落账与收尾
  - [x] TASK-LOG 登记（T-96/T-97/T-98/T-99）；`docs/04-设计/15-...` §八 施工修订；TODO 批次二 E-1 打勾
  - [x] 提交推送 origin/main（`7f323da` 交接文件改名 + `63bcd3d` E-1 实现与账目）；交接文件 `docs/07-证据/23-2026-12-05交接-E1落地完成.md`

# Task Dependencies

- Task 0 独立（可先行，与 1 并行）
- Task 1 → Task 2 → Task 3 → Task 4 → {Task 5, Task 6}（5、6 可并行）
- Task 6 依赖 Task 4；Task 7 依赖 Task 3/4（可与 5/6 并行开发）
- Task 8 依赖 Task 5+6+7 全部完成
- Task 9 最后
