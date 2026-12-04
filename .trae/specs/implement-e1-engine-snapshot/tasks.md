# Tasks

- [x] Task 0: 清理 61GB 验证产物
  - [x] 删除 `data/processed/o7_v13_par4_verify_20261204/wave_positions.jsonl`（61.37GB），保留 run 目录内 run_metadata.json 与两份日志
  - [x] TASK-LOG 登记 T-95：删除记录 + 释放空间数字 + 证据保留说明

- [x] Task 1: 状态盘点与设计落盘（影响分析）
  - [x] 穷举 core.py `_small_run` 折叠状态（state/up/dn/d/last_dir/last_ext/last_dead/前根 no_new_span/价格窗口 2*frac_k+1 根）
  - [x] 穷举 big_run 与 big_snaps 折叠状态（big/tops/pend/maxtop/k、SW 尾部、活波段 fold 变量 ext/cnt/span/last_new/last_hl/mi）
  - [x] 穷举 service.py 逐 bar 记录生成依赖的历史上下文（births/deaths、_big_series、_big_previous、guard/ext 序列、cum_gap 的 cg[出生根]、rank 池 seek 位置）
  - [x] 快照 JSON 结构定稿（版本捆绑、边界信息、状态字段）→ 设计记录落盘 `docs/04-设计/15-E1引擎状态快照设计-2026-12-05.md`

- [ ] Task 2: core.py 参数化重构（判定零改动）
  - [ ] 小层折叠循环支持注入初始状态 + 起始下标，并可导出终态；`small_run` / `small_run_trace` 保持既有签名与输出
  - [ ] 大层同理（big_run 状态可注入/导出，big_snaps 折叠状态可续）
  - [ ] 回归门禁：10 只样本（T-93 同批）重构前后事件/快照/trace/记录逐字节相同；130 项测试全绿

- [ ] Task 3: service.py 续算入口
  - [ ] `build_wave_positions` 增加可选续算参数（快照状态 + 新根），只产出新根记录；全量路径不变
  - [ ] 新根记录的 61 键逐字段与全量路径一致（含 v1.3 新字段与 gap_bars、rank 注入）
  - [ ] 130 项测试全绿 + 新增续算等价单测

- [ ] Task 4: malf/snapshot.py 快照序列化
  - [ ] 状态对象 ↔ JSON 序列化/反序列化（不用 pickle）；snapshot_format 版本号
  - [ ] snapshot_manifest.json：版本捆绑 + 每标的末根日期/根数；原子写；损坏/缺文件按"无快照"处理
  - [ ] 单测：round-trip（导出→恢复→继续 == 一次跑完）

- [ ] Task 5: build_service_history.py 快照生成
  - [ ] `--snapshots <dir>`：每标的处理完即写快照（原子写）；与 `--workers` 并行兼容；`--resume` 时不重算已完成标的的快照
  - [ ] 314 只 smoke：快照生成 + manifest 校验通过

- [ ] Task 6: incr_update.py 快照续算路径
  - [ ] `--snapshots <dir>`：加载快照→只算新根→写 delta→原子更新快照；记录回退事件（新股/边界不符/版本失效）
  - [ ] 回退路径复用现有整只回放；`--no-rank` / `--resume` / `--limit` 兼容
  - [ ] 20 只样本：截断输入双路对比（快照路径 vs 传统路径 delta JSONL 逐字节相同）

- [ ] Task 7: 等价性质测试套件
  - [ ] 随机切分测试：≥10 只真实标的 × ≥5 随机切分点，双路输出 0 差异
  - [ ] 边界用例：切在出生根/死亡根/过渡期/盘整成立根上；1 根新数据；活波段跨边界
  - [ ] 全套 130+ 项测试全绿

- [ ] Task 8: 314 只 smoke + 全市场快照生产与计时
  - [ ] 314 只 smoke（快照生成 → 人为截断增量 → 续算 → 双路对比）
  - [ ] 全市场：全量跑 + `--workers 4 --snapshots`（产出新基线 run 与 5,913 份快照；磁盘预算确认 ≥130GB 空闲）
  - [ ] 全市场增量计时落账：引擎段 ≤15 分钟且 ≥10 倍加速（R5 门禁，预定不得事后改）

- [ ] Task 9: 落账与收尾
  - [ ] TASK-LOG 登记（设计/实现/验证分条）；`docs/04-设计/15-...` 定稿；TODO 批次二 E-1 打勾
  - [ ] 提交推送 origin/main；交接文件更新

# Task Dependencies

- Task 0 独立（可先行，与 1 并行）
- Task 1 → Task 2 → Task 3 → Task 4 → {Task 5, Task 6}（5、6 可并行）
- Task 6 依赖 Task 4；Task 7 依赖 Task 3/4（可与 5/6 并行开发）
- Task 8 依赖 Task 5+6+7 全部完成
- Task 9 最后
