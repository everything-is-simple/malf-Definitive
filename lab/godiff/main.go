// 降配 Go/Python 对拍：只跑 5 只标的，逐日结构字段（dir/n/nsw/wave_age/hl/phase + rel），
// 与 Python before.json 同口径；不建全市场分位池（不输出 pct）。
package main

import (
	"encoding/csv"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strconv"

	"godiff/malf"
)

var targets = []string{"000001", "600519.SH", "300750", "601318.SH", "688981.SH"}

// resolveDefault 从当前目录逐级向上找工作区里的相对路径，
// 避免把盘符绝对路径写死在源码里（项目换盘/换目录后仍可运行）。
func resolveDefault(rel string) string {
	rel = filepath.FromSlash(rel)
	if wd, err := os.Getwd(); err == nil {
		for d := wd; ; {
			for _, cand := range []string{filepath.Join(d, rel), filepath.Join(d, "malf-Definitive", rel)} {
				if _, err := os.Stat(cand); err == nil {
					return cand
				}
			}
			parent := filepath.Dir(d)
			if parent == d {
				break
			}
			d = parent
		}
	}
	return rel
}

type rec struct {
	Symbol string  `json:"symbol"`
	Bars   int     `json:"bars"`
	First  string  `json:"first"`
	Last   string  `json:"last"`
	Small  []any   `json:"small"`
	Big    []any   `json:"big"`
	Rel    []any   `json:"rel"`
}

func main() {
	path := os.Getenv("MALF_BARS_CSV")
	if path == "" {
		path = resolveDefault("data/raw/history/bars_all_history.csv")
	}
	f, err := os.Open(path)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	defer f.Close()

	want := map[string]bool{}
	for _, s := range targets {
		want[s] = true
	}
	bars := map[string][]malf.Bar{}
	r := csv.NewReader(f)
	r.FieldsPerRecord = -1
	r.ReuseRecord = false
	if _, err := r.Read(); err != nil { // 表头
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	n := 0
	for {
		row, err := r.Read()
		if err != nil {
			break
		}
		n++
		s := row[0]
		if !want[s] {
			continue
		}
		o, _ := strconv.ParseFloat(row[2], 64)
		h, _ := strconv.ParseFloat(row[3], 64)
		l, _ := strconv.ParseFloat(row[4], 64)
		c, _ := strconv.ParseFloat(row[5], 64)
		bars[s] = append(bars[s], malf.Bar{Date: row[1], Open: o, High: h, Low: l, Close: c})
	}
	fmt.Fprintf(os.Stderr, "read rows %d, targets %d\n", n, len(bars))

	out := []rec{}
	for _, s := range targets {
		bs := bars[s]
		cn := len(bs)
		ev, sm := malf.SmallRun(bs)
		H := make([]int, cn)
		L := make([]int, cn)
		for i := 0; i < cn; i++ {
			H[i] = malf.Px(bs[i].High)
			L[i] = malf.Px(bs[i].Low)
		}
		bigs, alive := malf.BigRun(H, L, malf.SmallWaves(ev))
		bb := malf.BigSnaps(H, L, bigs, alive)
		rr := rec{Symbol: s, Bars: cn, First: bs[0].Date, Last: bs[cn-1].Date}
		for i := 0; i < cn; i++ {
			if sm[i] == nil {
				rr.Small = append(rr.Small, nil)
			} else {
				x := sm[i]
				rr.Small = append(rr.Small, []any{x.Dir, x.N, x.NoNewSpan, x.WaveAge, x.HLCount, x.Phase})
			}
			if bb[i] == nil {
				rr.Big = append(rr.Big, nil)
			} else {
				x := bb[i]
				rr.Big = append(rr.Big, []any{x.Dir, x.N, x.NoNewSpan, x.WaveAge, x.HLCount, x.Phase})
			}
			if sm[i] != nil && bb[i] != nil {
				rel := malf.LayerRelation(sm[i], bb[i])
				var sbh any
				if rel.SBH == nil {
					sbh = nil
				} else {
					sbh = *rel.SBH
				}
				rr.Rel = append(rr.Rel, []any{rel.Rel, sbh})
			} else {
				rr.Rel = append(rr.Rel, nil)
			}
		}
		out = append(out, rr)
	}
	enc, _ := json.Marshal(out)
	os.Stdout.Write(enc)
	fmt.Fprintln(os.Stderr)
}
