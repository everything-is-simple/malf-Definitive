"""T-137: historical outputs must not change when only future inputs change."""
import contextlib
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lab'))
import daily_state as daily
import malf_report_builder as report
import pit_audit as audit


T = '2020-12-31'
NEXT = '2021-01-04'


class HistoricalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for module, fields in [(daily, dict(BASE=str(self.root/'base'), DELTA=str(self.root/'delta'))),
                               (report, dict(STATE_DIR=self.root, IND_STATE=self.root/'index',
                                             DEAD_POOLS_PATH=self.root/'deaths'))]:
            p = patch.multiple(module, **fields)
            p.start()
            self.addCleanup(p.stop)
        self.header = 'symbol,date,open,high,low,close\n'
        Path(daily.BASE).write_text(self.header + 'B,2020-12-30,10,11,9,10\nB,2020-12-31,11,12,10,11\n', encoding='utf-8')

    def snapshot(self, future='', limit=0):
        Path(daily.DELTA).write_text(self.header + future, encoding='utf-8')
        with tempfile.TemporaryDirectory() as folder, patch.object(daily, 'read_day', return_value=[]), \
                patch.object(daily, 'read_classification', return_value={'B.SZ': ('future', 'future', 'future')}), \
                patch.object(sys, 'argv', ['daily_state', '--asof', T, '--out-dir', folder, '--limit', str(limit)]), \
                contextlib.redirect_stdout(io.StringIO()):
            daily.main()
            base = Path(folder)
            state = base/f'state_{T}.csv'
            if not state.exists():
                return None
            with state.open(encoding='utf-8-sig') as f:
                rows = list(csv.DictReader(f))
            manifest = json.loads((base/'input_manifest.json').read_text(encoding='utf-8'))
            return rows, manifest['universe'], manifest['error_rows']

    def test_asof_excludes_future_before_validation_and_limit(self):
        base = self.snapshot()
        self.assertIsNotNone(base)
        for future, limit in [('B,2021-01-04,nan,11,9,10\n', 0), ('B,2021-01-04,10,11,9,10\n'*2, 0),
                              ('A,2021-01-04,10,11,9,10\n', 0), ('A,2021-01-04,10,11,9,10\n', 1)]:
            with self.subTest(future=future, limit=limit):
                self.assertEqual(self.snapshot(future, limit), base)

    def test_asof_no_current_classification(self):
        self.assertEqual(self.snapshot()[0][0]['ind1'], '')

    def test_guard_moves_only_after_second_right_bar(self):
        bars = [(10, 5), (9, 6), (11, 7), (12, 8), (13, 9), (14, 7.5), (15, 9), (16, 10)]
        for count, expected in [(6, 5.), (7, 5.), (8, 7.5)]:
            text = ''.join(f'B,2020-12-{24+i},{lo},{hi},{lo},{hi}\n'
                           for i, (hi, lo) in enumerate(bars[:count]))
            Path(daily.BASE).write_text(self.header + text, encoding='utf-8')
            # Keep a second symbol at the cutoff for the earlier two snapshots.
            rows, _, _ = self.snapshot('C,2020-12-30,1,2,1,1\nC,2020-12-31,1,2,1,1\n')
            self.assertEqual(rows[0]['sym'], 'B')
            self.assertEqual(float(rows[0]['small_guard']), expected)

    def test_dates_and_bad_prices_quarantined(self):
        Path(daily.DELTA).write_text(self.header + 'A,0000-00-00,1,2,1,2\nC,2020-12-30,0,0,0,0\nD,2020-12-30,4,2,1,1\n', encoding='utf-8')
        errors = []
        self.assertEqual(daily.load_bars(verbose=False, errors=errors)[1], ['B'])
        self.assertEqual(len(errors), 3)

    def test_frequency_settlement_and_cache_order(self):
        for v in (1, 2):
            entry = {'small': [['UP', d, 0, n] + ([n] if v == 2 else []) for d, n in [(T, 1), (NEXT, 2)]],
                     'big': [['DN', T, 1, 3], ['DN', NEXT, 1, 4]]}
            report.DEAD_POOLS_PATH.write_text(json.dumps({'symbols': {'B': entry}, 'pool_format': f'dead-pool-v{v}'}))
            before = report.load_dead_pool_freq(T)
            self.assertEqual(report.load_dead_pool_freq(NEXT)['big']['DN']['n'], {3: 1, 4: 1})
            self.assertEqual(before, report.load_dead_pool_freq(T))
            self.assertEqual(before['small']['UP']['n'], {1: 1})
            self.assertEqual(before['big']['DN']['n'], {3: 1})
            self.assertEqual(before['small']['UP']['hl'], {1: 1} if v == 2 else {})

    def test_reports_cutoff_and_previous(self):
        with patch.object(report, 'available_state_dates', return_value=[T, NEXT]), \
                patch.object(report, '_get_time_series', return_value=[]) as series:
            row = dict(sym='B', name='', big_dir='UP', big_phase='wait', big_cnt='1', big_age='1',
                       big_nsw='0', big_pct_cnt='', big_pct_span='', small_dir='', small_phase='', small_n='', small_nsw='')
            report.render_on_demand(T, [row], symbols=['B'])
            report.render_motion(T, [row], [])
            self.assertGreaterEqual(series.call_count, 2)
            for call in series.call_args_list:
                self.assertEqual(call.args[1], [T])
        with self.assertRaises(ValueError):
            report.build_daily(T, NEXT, self.root)

    def test_wrong_day_index_and_stale_rows(self):
        report.IND_STATE.write_text(f'date,name\n{NEXT},future\n', encoding='utf-8')
        self.assertIn('缺失', report.render_index(T))
        path = self.root/f'state_{T}.csv'
        path.write_text(f'sym,date,stale,processed,name,ind1\nB,{NEXT},0,1,X,Y\nC,{T},1,1,X,Y\nD,{T},0,1,X,Y\n', encoding='utf-8')
        rows = report.load_state(T)
        self.assertEqual([r['sym'] for r in rows], ['D'])
        self.assertEqual(rows[0]['ind1'], '')
        self.assertEqual(report._get_time_series('C', [T]), [])

    def test_negative_control_and_missing_rows(self):
        past = dict(bar_dt=T, new_count=2)
        future = dict(bar_dt=NEXT, new_count=3)
        self.assertEqual(audit.compare([past], [dict(past, new_count=future['new_count'])])['differences'], {'new_count': 1})
        self.assertEqual(audit.compare([past], [])['differences'], {'row_count': 1})

    def test_first_future_distribution(self):
        rows = [(20201231, 1, 1, 1, 1), (20210104, 1, 1, 1, 1)]
        for fn in (daily.adj_series, audit.history.adj_series):
            self.assertEqual(fn(rows, [(20210104, 0, 0, 10, 0)]), [1, 2])

    def test_history_builder_keeps_short_prefixes(self):
        history = audit.history
        path = self.root/'sz'/'lday'/'sz301718.day'
        path.parent.mkdir(parents=True)
        path.touch()
        target = self.root/'all.csv'
        rows = [(20200101+i, 10., 11., 9., 10.) for i in range(30)]
        with patch.multiple(history, VIP=str(self.root), OUT_DIR=str(self.root),
                            OUT_ALL=str(target), YEARLY_DIR=str(self.root/'years'),
                            MANIFEST=str(self.root/'manifest.json'), YEAR_FROM=2020, YEAR_TO=2020,
                            load_gbbq=lambda: {}), contextlib.redirect_stdout(io.StringIO()):
            for n in (0, 1, 29, 30):
                with patch.object(history, 'read_day', return_value=rows[:n]):
                    history.main()
                with target.open(encoding='utf-8') as f:
                    stored = list(csv.DictReader(f))
                self.assertEqual([r['date'] for r in stored], [daily.fmt(r[0]) for r in rows[:n]])
