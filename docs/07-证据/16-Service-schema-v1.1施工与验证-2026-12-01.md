# 16 · Service schema v1.1 施工与验证（2026-12-01）

> 性质：**证据（E1）**。Step 10 设计 = `04-设计/09-Service-schema-v1.1设计.md`（已签署）；本文件记 Step 11 实现、Step 12 测试、Step 13 全历史验证。
> 规则版本一个未动；只 bump `schema_version` / `service_version` → v1.1。

---

## 一、Step 11 实现（改动面）

| 文件 | 改动 |
|---|---|
| `malf/percentile.py` | `ExpandingPool.seek(date)`：把池重置到"死亡日 ≤ date"前缀（逐标的顺序查询用）；预计算死亡日列表 |
| `malf/service.py` | 键 46 → 57；`_apply_candidates`（双候选平铺）取代 `_select_candidate`；活波段 `active_guard_*` / `progress_extreme_*`；大层候选镜像小层；`_big_guard_index` 改按换位记录取当根值（A3）；`_big_series` 线性预计算守护点 / 进度极值序列；`collect_dead_waves` / `build_rank_pools` / `_fill_rank`；校验器补 v1.1 字段类型与跨字段一致性；`write_run_metadata(extra=)` |
| `lab/build_service_history.py` | 两遍跑：第 1 遍只跑 Core 收全市场已死波段建池，第 2 遍产记录并填分位；`--no-rank` 可跳过；metadata 带 `rank_injected` / `rank_pool` / `rank_rule` |
| `tests/test_service.py` | +11 例（v1.1） |
| 权威 md | §4.2.5 两条【已裁决（2026-12-01）】、§4.2.10 版本注册与字段状态表、L855/861/865/867 四处口径；阅读版重建（Edge） |

### A3：施工中新发现并修正

大层活波段与过渡记录的守护枢轴，v1.0 用**波段最终守护价**在 `[b, i]` 里回找——守护点上移过的波段，前段 K 线找到的是未来才出现的点（找不到时退回出生根）。314 只实测（`.workbuddy/tmp/b1_big_guard_probe.py`）：

| 项 | 数量 | 占比 |
|---|---|---|
| 大层活记录 | 323,159 | — |
| 守护枢轴位置错 | 323,048 | 99.97% |
| 守护价格错 | 178,054 | 55.1% |

修正：按 `moves` 换位记录取"最后一根 ≤ i 的换位"；尚无换位时 = 出生所依小波段的盘整低点 / 高点（`zone[0]`，16,446/16,446 条出生事件验证 `guard == L/H[zone[0]]`）。`broken_guard_price` 在死亡根不受影响（v1.0/v1.1 对照 0 差异），只修枢轴位置。

---

## 二、Step 12 测试与验证

### 单元（`python -m unittest discover -s tests`）：75 例 OK（64 + 11）

新增 11 例覆盖：键数 57 / 旧标量废止；活波段四字段必填且非活为 null；双候选两向各发、`candidate_count` 与实际一致；大层非活记录候选与小层逐字段相等；**A3**：大层活记录 `active_guard_*` / `progress_extreme_*` 与独立推算逐根相等；校验器拒绝 v1.1 脏记录（计数不符、活缺守护、负价、分位越界、候选缺伴随字段、非活带守护）；`seek` 与逐日推进等价（含回退）；池 < 30 为 None、= 30 有值；**截断重放**：全量池 vs 截断池（400/600 根）分位逐点相同；分位与 4.3.3 公式独立重算逐点相同；runner 带 / 不带 rank 的 metadata 与记录。

### 314 只 smoke（`data/processed/o7_v11_smoke_20261201`，E1）

| 验证 | 做法 | 结果 |
|---|---|---|
| 记录数 | — | 685,500 = 342,750 × 2，与 v1.0 相同 |
| 分位对照 | 9,374 个采样点（`first_run_1128/percentile_first.json` 的 `pct_n_exp` / `pct_span_exp`，小 4,013 + 大 5,361）vs Service `update_rank` / `stagnation_rank` | **0 不一致** |
| 分位填充 | 活记录 | 566,388 条非 null（小 244,120 / 大 322,268） |
| v1.0 → v1.1 逐字段回归 | 685,500 条 × 共有字段 | 仅 3 类差异：`run_id`（run 名）、`update_rank` / `stagnation_rank`（新填）、大层 `broken_guard_pivot_id` 17,516 条（A3）；**其余 50 字段逐点不变** |
| 分位池规模 | metadata `rank_pool` | 小 UP 7,806 / DN 8,403（= 16,209 已死）；大 UP 2,230 / DN 2,466 |
| 耗时 | 314 只两遍 | 3m23s |

---

## 三、Step 13 全历史验证（进行中）

- 命令：`python lab/build_service_history.py data/raw/history/bars_all_history.csv data/processed/o7_v11_full_history_20261201 --source-run-id c27-bars-all-history --run-id o7-v11-full-history-20261201`
- 日志：`.workbuddy/tmp/o7_v11_full_history_20261201.log`
- 预期：36,743,068 条；5,913 只；1990-12-19..2026-11-27；ordered writer + v1.1 校验器全程 0 违例（写入时逐条强制）；metadata `rank_injected=true`。
- 实测数字：records=36,743,068；symbols=5,913；dates=1990-12-19..2026-11-27；first=000001，last=920992.BJ；600519.SH=12,104条；JSONL 56.91GB；ordered+v1.1校验全程0违例；rank_injected=true；rank_pools: small(UP=435,632/DN=445,331), big(UP=112,538/DN=113,292)；耗时pass1=585s+pass2=17,301s=总计296min(4h56m)；run `o7_v11_full_history_20261201`；验收通过 2026-12-02。

---

## 四、复现三步曲

1. **数据从哪来**：314 只 `data/raw/bars.csv`（342,750 行）；全历史 `data/raw/history/bars_all_history.csv`（18,371,534 行，manifest `c27`）；代码 @ 本次提交（`malf/service.py` `SERVICE_VERSION = malf-service-v1.1`）。
2. **跑什么**：
   - `python -m unittest discover -s tests`
   - `python lab/build_service_history.py data/raw/bars.csv data/processed/o7_v11_smoke_20261201 --source-run-id bars-314-20261201 --run-id o7-v11-smoke-20261201`
   - `python .workbuddy/tmp/b1_big_guard_probe.py`（A3 现状数字，对读 v1.0 代码时用 `git show 45d9b6e:malf/service.py`）
3. **该看到**：75 tests OK；smoke `records=685500`；分位对照 9,374 点 0 不一致；回归仅 `run_id` / 两个分位 / 大层 `broken_guard_pivot_id`（17,516）三类差异；A3 探针 `pivot=323048 / price=178054`。
