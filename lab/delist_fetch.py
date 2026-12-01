"""T-57 第 1 步：拉交易所退市名单（免费源，akshare 封装）。

来源：
  上交所  stock_info_sh_delist()  —— 上交所官网「终止上市公司」栏目
  深交所  stock_info_sz_delist(symbol="终止上市公司") —— 深交所官网同名栏目
产物（data/raw 只进不改，按日建目录）：
  data/raw/delist_20261201/sh_delist.csv
  data/raw/delist_20261201/sz_delist.csv
  data/raw/delist_20261201/manifest.json

验证要点（E1）：行数、列名、样本抽查打印。
"""
import json
import os
import sys
import time

import akshare as ak

OUT = r'I:\malf-Definitive\data\raw\delist_20261201'
os.makedirs(OUT, exist_ok=True)

result = {}
for tag, fn, kw in [
    ('sh', ak.stock_info_sh_delist, {}),
    ('sz', ak.stock_info_sz_delist, {'symbol': '终止上市公司'}),
]:
    t0 = time.time()
    try:
        df = fn(**kw)
    except Exception as e:
        result[tag] = {'ok': False, 'error': '%s: %s' % (type(e).__name__, e)}
        print(tag, 'FAIL', result[tag]['error'], flush=True)
        continue
    p = os.path.join(OUT, '%s_delist.csv' % tag)
    df.to_csv(p, index=False, encoding='utf-8-sig')
    result[tag] = {'ok': True, 'rows': len(df), 'cols': list(df.columns),
                   'seconds': round(time.time() - t0, 1), 'file': p}
    print(tag, 'OK rows=%d cols=%s' % (len(df), list(df.columns)), flush=True)
    print(df.head(5).to_string(), flush=True)

with open(os.path.join(OUT, 'manifest.json'), 'w', encoding='utf-8') as fh:
    json.dump({'fetched': time.strftime('%Y-%m-%d %H:%M'),
               'akshare': ak.__version__, 'result': result}, fh, ensure_ascii=False, indent=2)
print('manifest ->', OUT)
