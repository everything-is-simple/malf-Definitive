# MALF Definitive · 个人研究型量化实验工作台

一个人的研究台。只做三件事：把 MALF 规则想清楚 → 在真实 A 股日线上跑出证据 → 签署后再写实现。

**开工必读顺序**：先读 [五系统权威入口与适用边界](docs/00-流程/01-MALF五系统权威入口与适用边界.md)，再读 [固定工作流与证据链规范](docs/00-流程/00-固定工作流与证据链规范.md)、本仓 v3.1 规则权威、[跨系统数据源权威](docs/05-权威/个人研究量化数据源权威定义（MALF统一数据源层）-2026-12-21.md) 和观察手册。入口规范未读完前，不得开始实现、生产运行或引用读数。

**Python 环境（本机记录）**：项目配置 Python 3.10；Conda `.venv` 当前实测 3.10.22。该版本信息不是跨仓统一或生产迁移决定。

当前稿：[MALF增强版v3.1A股权威定义-2026-12-03.md](docs/05-权威/MALF增强版v3.1A股权威定义-2026-12-03.md)（**唯一规则权威**：v3.1 + C27 语义，P1–P34 全签；2026-11-26 签署原件、11-27/11-28 勘误补签（P28–P31），2026-12-03 增强版签署，**2026-12-04 用户裁决增强版为唯一权威**；P32–P34 派生读数已生效，P34 乙口径 2026-12-04 签署（Service v1.3）。同目录另有 html/pdf/阅读版三份派生物；已签原件四份移除，备份在 `docs/archive/05-权威-2026-12-03-旧版/` 与 `MALF终极权威定义（A股版）-PRE.7z`）

**v3.1 已封账（2026-12-05 终版）**，规则层定型、61 键、唯一基线 `o7_v13_e1_20261205`（36,743,068 条 / 5,913 只 / 64.35GB）、**当前测试树 233 例**（封账当时 177 例，后续观察层与重建驱动测试见下方目录说明）、增量线墙钟 376s、观察层对拍 PASS、无待分派项；E-4 暂缓、IN-6 / V-08–V-10 现在不做。封账后本目录只读，改动需重走 19 步。

## 一张图

```mermaid
flowchart LR
    D["docs<br/>规则"] --> L["lab<br/>实验"]
    R["data/raw<br/>原始行情"] --> L
    L --> P["data/processed<br/>加工结果"]
    P --> F["lab/figs<br/>看图"]
    F -- "E1 证据写回" --> D
    D -- "签署之后才建" --> M["malf 实现<br/>tests 测试"]
```

**封账后本目录只读**：改引擎 / 61 键 / 任何 `*_version` 常量 / 权威定义，需按 19 步重走（Step 2 草案 → Step 6 冻结 → 施工 → 验证 → 签署 → 全历史重跑 → 封账）。新方向（v3.2）在独立目录推进，不回改本目录。

## 目录

| 目录 | 放什么 | 规矩 |
|---|---|---|
| `docs/` | 当前稿；`malf-definitive-figs/` 是进了文档的编号图；`pictures/` 是截图和书页；`archive/` 是 v1.0–v3.0 历史版本 | 只改当前稿。`archive/` 封存，只读 |
| `data/raw/` | 原始行情：`bars.csv`（314 只）、`bars_all.csv`（全 A 股）、`_a_share_10y_*.parquet`（全 A 股 10 年三种复权，hithink 导出底账） | 只进不改 |
| `data/processed/` | 脚本产物，一次实跑一个文件夹 | 不手改，删了能重跑 |
| `lab/` | 实验脚本；`figs/` 是看图用的未编号图；`legacy/` 是旧稿 | 一个脚本只做一件事，只用 Python 标准库 |
| `malf/` | 权威实现（2026-11-26 定义层签完后建）：`core.py` 引擎、`percentile.py` 分位、`service.py`（O7 Service scalar schema **v1.3**，**61 键**，`wave-position-v1.3` / `malf-service-v1.3`；v1.2 新增 P32 `prior_dir` / P33 `beyond_frame` / P34 `box_type` 三个派生读数；v1.3 P34 升乙口径并新增 `consolidation_birth_bar`）、`snapshot.py`（快照序列化与续算入口）；`python -m malf` 全样本首跑并自核对。2026-11-27 起倒算继承的读数按时点算（P28）；同日起两层按同一根对齐（P30）：快照带守护序列与三态，另报两层关系 | 封账后只读 |
| `tests/` | 测试：引擎 golden、分位契约、P28 倒算继承、P28 截断重放、P30 两层三态与关系、P20 盘整边界、Service 61 键覆盖与校验器、R8 歧义口径、断点续传、v1.2 三派生字段、v1.3 闪破判定与回归、快照/续算/增量/边界闸相关测试（**233 例**；2026-12-05 封账时 177 例；T-108 新增 `test_report_builder_display.py` 11 例、T-111 新增 `test_fetch_industry_index_daily.py` 10 例；T-113 `test_daily_state_identity.py` 3 例、T-115 `test_sw_classification.py` 3 例、T-116/118 `test_rebuild_history.py` 25 例、T-120 同文件新增 4 例。2026-12-07 20:19 全量实跑 `Ran 233 tests`，OK：断言失败 0、报错 0；此前 60 例临时目录清理报错已按问题清单 L-05 改用基础解释器解决） | 改引擎必须全绿 |

## 规矩

1. 规则只认当前稿。条款标【继承】【裁决】【新增｜待确认】；证据标 E1 实测 / E2 原文 / E3 项目自述 / E4 推断。
2. 实验只读 `data/raw`，只写 `data/processed` 和 `lab/figs`。要进文档的图才编号，放进 `docs/malf-definitive-figs/`。
3. 结论写回当前稿的证据底账，带上脚本的路径。
4. 长期规矩：数据、截图、`.workbuddy/` 只留本机，不入库（见 `.gitignore`）。

## 跑实验

```bash
python lab/p20_real_c.py     # 小波段（已裁决：守护点随最新确认的 HL 上移），打印文档 4.6.7 的表 -> data/processed/p20_real_c/events.json
python lab/p20_real_chart.py 002899 2020-03-16 2020-08-24 a   # 画一段真实日线：盘整区、新高第几只、守护点台阶 -> lab/figs/p20c_a.svg
python lab/p20_real.py       # 对照：小波段守护点出生后不动 -> data/processed/p20_real/events.json
python lab/nested.py         # 大小波段嵌套，三种写法 A / B / C -> data/processed/nested/nested.json
python lab/big_from_small.py # 大波段从小波段推（八步），前顶两种读法对比 -> data/processed/big8/big8.json、lab/figs/big8_up.svg、big8_dn.svg
python lab/big_real.py       # 大波段（丙）首跑 -> data/processed/big/big_events.json
python lab/quant_charts.py   # 按总只数分档挑例子画图 -> lab/figs/wave_q*.svg
python lab/nested_chart.py A # 画一条上涨、一条下跌大波段 -> lab/figs/nested_up.svg、nested_dn.svg
python lab/pct_chart.py 000001 a  # 单标的5年全景：K线+大波段时间带+新高第几只+守护台阶，下方逐bar扩展窗分位 -> lab/figs/pct_000001_a.svg
python -m malf data/raw/bars.csv data/processed/first_run_1127r3       # 314 只：引擎 + 分位 -> 文档 4.6.3 的表
python -m malf data/raw/bars_all.csv data/processed/full_run_1127r3   # 全 A 股（窗口内有 K 线的 5328 只）：引擎 + 分位 -> 图 13；同一次运行还报两层关系四格、三态占比 -> 文档 4.6.8
python lab/joint_audit.py            # 系统审查：两层各自量到了什么、合在一起多不多给信息 -> 文档 4.6.8 的三张表 -> data/processed/joint_audit/
python lab/whatif_continue_span.py   # 对照：同向重生「接着数」的波及面（P29 没选的乙）-> data/processed/whatif_continue_span/
python lab/review5_check.py data/raw/bars_all.csv   # 外审第五轮对账：盘整低点是不是严格分形（4.2.5）、同根事件可达性（4.2.7）、分板块对照（P7）-> data/processed/review5_check/
python lab/full_dist_cdf.py                                          # 画图 13（读上面两个文件夹）
sort -t, -k1,1 -k2,2 data/raw/bars_all.csv | python lab/limit_flat_stat.py   # 一字板与相邻两根最高价相等的数量 -> 文档 5.4
```
## 每日增量（正式线）

```bash
# 1. 生成清单（新增根 / 新股 / 无新增）
python lab/incr_update.py --prev-run data/processed/<上轮 run> \
  --bars data/raw/history/bars_all_history.csv \
  --out data/processed/<run> --run-id <run> \
  --source-run-id c27-bars-all-history \
  --snapshots data/state/snapshots --manifest-only

# 2. 执行增量（快照续算 + 分位池增量 + 三道闸，全市场约 376s；--resume 可续）
python lab/incr_update.py --prev-run data/processed/<上轮 run> \
  --bars data/raw/history/bars_all_history.csv \
  --out data/processed/<run> --run-id <run> \
  --source-run-id c27-bars-all-history \
  --snapshots data/state/snapshots

# 3. 增量后校验（应 11 项全 PASS）
python lab/verify_incr.py --prev-run data/processed/<上轮 run> \
  --incr-run data/processed/<run> \
  --bars data/raw/history/bars_all_history.csv
```
## Windows 日更排程（2026-12-09 实机核验）

正式日更由 `../myeye-malf/scripts/tasks/daily_scheduler.py left` 承载，Windows 任务 `MALF-LeftDaily` 已启用，Administrator 交互式 Limited，工作日 16:10；统一 Python `C:/Python315/python.exe`，工作目录 `../myeye-malf`。驱动检查市场末根、最多 12 次 5 分钟重查、同日产物、并发重建/日更进程，并在左眼与观察台链开跑前只读检查全历史 OHLC 文件。首次新任务运行尚待当日日志验收；WorkBuddy 自动化状态未核实，避免双重调度。

旧 `MALF-RebuildResume` 21:30 任务按既有安排保留至 2026-12-11；动态 HTTP 常驻服务不设排程。T-123 中记录的 WorkBuddy 日更链属于历史运维事实，不作为当前唯一调度入口；WorkBuddy 是否仍存在须另行核验，不能据此声称已停。

**运行前提**：通达信数据须先完成当日收盘同步；失败只报告，不由文档约定自动重试或改写规则/底座。调度状态、最近退出码和日志以父代理实机核验为准。

## v3.1 封账复现命令

```bash
cd /i/malf-Definitive

# 1. 全量测试（应 233 tests；2026-12-05 封账 177 例 → T-108/T-111 两个观察层测试文件 21 例 → T-113 走势身份 3 例、T-115 申万分类 3 例、T-116/118 重建驱动 25 例、T-120 重建驱动新增 4 例。2026-12-07 20:19 实测 Ran 233，OK；此前 60 例临时目录清理报错已按 L-05 解决）
python -m unittest discover -s tests

# 2. 全历史重建基线（4 worker + 快照，约 85 分钟：pass1 476s + pass2 4,584s）
python lab/build_service_history.py data/raw/history/bars_all_history.csv \
  data/processed/<新run名> \
  --source-run-id c27-bars-all-history --run-id <新run-id> \
  --workers 4 --snapshots data/state/snapshots

# 3. 每日增量（见上方"每日增量（正式线）"三步）

# 4. 增量后校验（见上方第 3 步）

# 5. E-1 等价性证据（120 切点，应 0 差异）
python lab/e1_equiv_check.py

# 6. E-5 分位池等价性（220 只，应 VERDICT=PASS、11 项全过）
python lab/e5_pool_check.py data/raw/history/bars_all_history.csv --symbols 220 --offset 2400

# 7. 观察层对拍（应 VERDICT=PASS；约 4 分钟，其中扫基线切段约 226s）
python lab/obs_paircheck.py \
  --state data/processed/history/daily/state_2026-11-27.csv \
  --prev-run data/processed/o7_v13_e1_20261205 \
  --out <报告路径.json> \
  --extra-bars data/raw/history/bars_delta.csv
```

**该看到什么**：第 1 步 233 tests（封账基线 `o7_v13_e1_20261205` 时 177 例；其后的差额来自 T-108 / T-111 两个观察层测试文件 21 例、T-113 走势身份 3 例、T-115 申万分类 3 例、T-116 / T-118 重建驱动 25 例、T-120 重建驱动新增 4 例）；此前本机额外出现的 60 例临时目录清理报错（WinError 5）已按 L-05 解决，应看到断言失败 0、报错 0；第 4 步 `11 项全 PASS`；第 5 步 `0 差异`；第 6、7 步 `VERDICT=PASS`。对不上即环境 / 数据 / 规则版本变了，须另立 run 重测，不可沿用本封账数字。

## v3.1 唯一基线引用口径

引用任何 v3.1 读数时必须带这张表：

| 项 | 值 |
|---|---|
| 规则权威 | `docs/05-权威/MALF增强版v3.1A股权威定义-2026-12-03.md`（P1–P34 全签） |
| `core_rule_version` | `malf-core-v3.1` |
| `lifespan_rule_version` | `malf-lifespan-v3.1` |
| `pivot_detection_rule_version` | `fractal_k2_v1.0` |
| `core_event_ordering_version` | `core-event-order-v1` |
| `price_compare_policy` | `hfq_x100_halfup_v1` |
| `service_version` | `malf-service-v1.3` |
| `schema_version` | `wave-position-v1.3`（61 键） |
| 快照格式 | `e1-v1` |
| 分位池格式 | `dead-pool-v1` |
| 输入指纹格式 | `input-fp-v1` + 两把哈希（`hist_sha256` / `full_sha256`） |
| 唯一基线 run | `data/processed/o7_v13_e1_20261205`（36,743,068 条 / 5,913 只 / 64.35 GB） |
| 数据 | `data/raw/history/bars_all_history.csv`，5,913 只 / 18,371,534 根 / 1990-12-19 ~ 2026-11-27 / 后复权含退市 342 |

## 数据来历

`data/raw/bars.csv`：取自 `B:/arc-pinbar/data/db/arc-pinbar.db` 的 `bar` 表。314 只 A 股，2020-01-02 到 2024-12-31 日线，后复权价（锚定 2020-01-02，**未舍入**，全行超 2 位小数），去掉停牌根。导出语句没有留档。

`data/raw/_a_share_10y_{raw,qfq,hfq}.parquet`：hithink-finance CLI `db export` 自本地 DuckDB（`data sync` 全量同步，2026-11-26）。2016-11-28 到 2026-11-26 全部 A 股 5581 只日线，三种复权口径各一份。

`data/raw/bars_all.csv`：由 `_a_share_10y_hfq.parquet` 导出，取 2020-01-01 到 2024-12-31，后复权未舍入，代码去 `.SZ` 后缀。库内 5581 只里，这个窗口内有 K 线的是 5328 只（5,561,996 根）。全市场引擎跑这个：`python -m malf data/raw/bars_all.csv data/processed/full_run_1127r3`（定稿引用数字以 `*_1127r3` 两个文件夹为准）。
【取舍｜已签】① 现况上市、**不含已退市**（P4 含退市暂无法满足，hithink 库无退市数据；退市可得时补入，自动生效）；② 与旧 `bars.csv` 是同一复权链（逐日比值恒定），仅精度与锚点不同——引擎事件结构 220 只参考标的中 217 只完全一致，3 只（000711、002555、300071）因供应商复权处理差异分叉，属数据差异非引擎 bug。

`lab/nested.py`、`lab/big_from_small.py` 是 2026-11-26 的对照脚本，2026-11-27 已同步成 P28 口径（倒算继承的读数 = 旧大波段死那根小波段已记的只数；产物带 `since` / `cnt0`）。同一份价格下与 `malf/` 逐条一致；它们用未取整价格，和引擎的 P25 取整口径比，314 只里 30 只有取整临界差异（清单 48 条、只数 17 条）。引用数字以 `malf/` 为准。

---

## 术语统一说明（观察台 X-02 甲案，2026-12-07 用户裁决）

观察台（myeye-malf）统一三系统中文主词，左眼 v3.1 权威定义中的术语对应如下：

| 左眼 v3.1 权威定义 | 观察台统一主词 | 字段名保持不变 | 说明 |
|---|---|---|---|
| 推进次数 | **推进序数** | big_cnt | v3.1 权威定义 mermaid 图使用"推进次数" |
| 未推进时长 | **未推进根数** | big_nsw | v3.1 D-18 定义为 no_new_span |
| （字段输出，权威定义未提） | **结构年龄** | big_age | 本段大波段已活了多少根（倒算继承后的年龄） |
| 守护价 | **守护价** | big_guard | 后复权元；观察台对比时右眼用"守护价·右（权息连续化/不复权）" |

**原则：**
- 权威定义正文不改（已签署，P1–P34 全部生效）
- 字段名 `big_cnt / big_nsw / big_age / big_guard` 一律不动
- 观察台对外报告、仪表盘、compare.md 均用统一主词
- 三系统术语对照表权威文件：`../myeye-malf/myeye/terms.py`

**补充定义：**
- **结构年龄**（big_age）：本段大波段已经活了多少根（倒算继承后的年龄，P-28）。对应右眼 `bars_alive`（击穿出生后的年龄，不含继承）。
