import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'lab'))

import daily_state  # noqa: E402


class DailyInputErrorTests(unittest.TestCase):
    def test_bad_symbol_rows_are_quarantined_and_recorded(self):
        header = ['symbol', 'date', 'open', 'high', 'low', 'close']
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / 'base.csv'
            delta = Path(td) / 'delta.csv'
            with base.open('w', encoding='utf-8', newline='') as f:
                w = csv.writer(f)
                w.writerow(header)
                w.writerow(['000001', '2026-01-01', '10', '11', '9', '10'])
                w.writerow(['000001', '2026-01-02', 'bad', '11', '9', '10'])
            delta.write_text('', encoding='utf-8')
            errors = []
            with mock.patch.object(daily_state, 'BASE', str(base)), \
                 mock.patch.object(daily_state, 'DELTA', str(delta)):
                rows, symbols = daily_state.load_bars(verbose=False, errors=errors)
            self.assertEqual(rows, {})
            self.assertEqual(symbols, [])
            self.assertEqual(errors[0]['symbol'], '000001')
            self.assertEqual(errors[0]['error_class'], 'ValueError')

    def test_duplicate_dates_are_quarantined(self):
        header = ['symbol', 'date', 'open', 'high', 'low', 'close']
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / 'base.csv'
            delta = Path(td) / 'delta.csv'
            with base.open('w', encoding='utf-8', newline='') as f:
                w = csv.writer(f)
                w.writerow(header)
                for _ in range(2):
                    w.writerow(['000001', '2026-01-01', '10', '11', '9', '10'])
            delta.write_text('', encoding='utf-8')
            errors = []
            with mock.patch.object(daily_state, 'BASE', str(base)), \
                 mock.patch.object(daily_state, 'DELTA', str(delta)):
                rows, symbols = daily_state.load_bars(verbose=False, errors=errors)
            self.assertEqual(rows, {})
            self.assertEqual(symbols, [])
            self.assertEqual(errors[0]['error_class'], 'DuplicateDate')


if __name__ == '__main__':
    unittest.main()
