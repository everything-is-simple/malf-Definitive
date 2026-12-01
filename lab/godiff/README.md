# godiff：降配 Go/Python 对拍（只跑 5 只标的）

只比结构字段（`dir / n / no_new_span / wave_age / hl_count / phase` + `rel`），不比 pct。

## 准备（用前先复制 Go 引擎源码，不入库）

```powershell
cd I:\malf-Definitive\lab\godiff
New-Item -ItemType Directory -Force -Path malf
Copy-Item I:\arc-pinbar\internal\malf\core.go,`
          I:\arc-pinbar\internal\malf\levels.go,`
          I:\arc-pinbar\internal\malf\market.go,`
          I:\arc-pinbar\internal\malf\percentile.go,`
          I:\arc-pinbar\internal\malf\types.go  .\malf\ -Force
```

## 跑

```powershell
$env:MALF_BARS_CSV='I:\malf-Definitive\data\raw\history\bars_all_history.csv'
go run . > ..\..\data\processed\gap_bars_20261130\go_after.json
cd ..\..
.\.venv\Scripts\python.exe lab\gap_bars_verify.py godiff
```

## 2026-11-30 结果（勘误同步前）

| 标的 | bar | small 差异根 | big | rel | 字段 |
|---|---|---|---|---|---|
| 000001 | 8,501 | 65 | 0 | 0 | 仅 `hl` |
| 600519.SH | 6,052 | 51 | 0 | 0 | 仅 `hl` |
| 300750 | 2,055 | 17 | 0 | 0 | 仅 `hl` |
| 601318.SH | 4,734 | 8 | 0 | 0 | 仅 `hl` |
| 688981.SH | 1,539 | 86 | 0 | 0 | 仅 `hl` |
| 合计 | 23,881 | 227（0.95%） | 0 | 0 | — |

原因：arc-pinbar `internal/malf/core.go` L183 无条件 `state.hl++`，未同步 MALF 2026-11-28 勘误（严格突破守护点才 +1）。详见 `docs/07-证据/11-AQ11停牌缺口影响面-2026-11-30.md` §9。

## 2026-12-01 结果（core.go 勘误同步后，T-59）

用户授权后 arc-pinbar `core.go` 已同步勘误（抬点/`hl+1`/事件仅在严格越过时发生）。同 harness 重跑：

| 标的 | bar | small | big | rel |
|---|---|---|---|---|
| 五只合计 | 23,881 | **0** | **0** | **0** |

**Go/Python 结构字段逐日一致（ALL GREEN）**。本次只覆盖 `malf/core.go` 进 `malf/`（未拷工作区带未提交改动的 `levels.go`，godiff 编译不依赖它）。
