import csv
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from pandas.testing import assert_frame_equal
from csv_input import load_csv
from analytics import METRICS, analyze, load, save


class CsvImportTest(unittest.TestCase):
    def test_formats(self):
        for sep, encoding in [(';', 'utf-8-sig'), (',', 'cp1251'), ('\t', 'utf-16')]:
            with self.subTest(sep=sep, encoding=encoding), tempfile.TemporaryDirectory() as d:
                p = Path(d) / 'data.csv'
                with p.open('w', encoding=encoding, newline='') as f:
                    w = csv.writer(f, delimiter=sep)
                    w.writerow(['date', 'user_id', 'is_enabled', 'name', 'mail_sent_letters_count'])
                    w.writerow(['01.10.2026', '123456789012345678901', 'false', 'Тест, имя', ''])
                    w.writerow(['2026-10-02', '123456789012345678902', 'true', 'Тест', '0'])
                x = load_csv(p)
                self.assertEqual(x.user_id.tolist(), ['123456789012345678901', '123456789012345678902'])
                self.assertEqual(x.is_enabled.tolist(), [False, True])
                self.assertTrue(x.mail_sent_letters_count.isna().iloc[0])
                self.assertEqual(x.mail_sent_letters_count.iloc[1], 0)

    def test_invalid(self):
        for content in [
            'date;user_id;is_enabled\n2026-10-01;1.13E+15;true\n',
            'date;user_id;is_enabled\n2026-10-01;123.0;true\n',
            'date;user_id;is_enabled\n2026-10-01;;true\n',
            'date;user_id;is_enabled\n2026-10-01;123;maybe\n',
            'date;user_id;is_enabled\n2026-02-30;123;true\n',
            'date;user_id;is_enabled\n2026-10-01;123;true;extra\n',
            'date;user_id;is_enabled;user_id\n2026-10-01;123;true;456\n',
            'date;user_id;is_enabled\n',
            'user_id;active_days\n123;10\n',
            'date;user_id;is_enabled;mail_sent_letters_count\n2026-10-01;123;true;-1\n',
        ]:
            with self.subTest(content=content), tempfile.TemporaryDirectory() as d:
                p = Path(d) / 'data.csv'
                p.write_text(content, encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_csv(p)

    def test_decimal_null_and_boolean(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'data.csv'
            p.write_text('date;user_id;is_enabled;telemost_conferences_total_time_minutes;disk_last_usage_date\n'
                         '2026-10-01;123;да;1,5;NULL\n'
                         '2026-10-02;123;;NA;01.10.2026\n', encoding='utf-8')
            x = load_csv(p)
            self.assertEqual(x.iloc[0].telemost_conferences_total_time_minutes, 1.5)
            self.assertTrue(pd.isna(x.iloc[1].is_enabled))
            self.assertTrue(pd.isna(x.iloc[1].telemost_conferences_total_time_minutes))
            self.assertEqual(x.iloc[1].disk_last_usage_date, '2026-10-01')

    def test_json_csv_analytics_parity_and_duplicates(self):
        rows = synthetic_rows()
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / 'data.json', Path(d) / 'data.csv'
            a.write_text(json.dumps({'items': rows}), encoding='utf-8')
            pd.DataFrame(rows).to_csv(b, index=False)
            raw_json, partial_json = load([a])
            raw_csv, partial_csv = load([b])
            self.assertFalse(partial_json)
            self.assertTrue(partial_csv)
            for left, right in zip(analyze(raw_json)[:4], analyze(raw_csv)[:4]):
                assert_frame_equal(left, right)
            self.assertTrue(load([b, a])[1])
            self.assertTrue(load([a, b])[1])
            combined, partial = load([b, b])
            result = analyze(combined, partial=partial)
            self.assertEqual(result[4]['duplicates_removed'], len(rows))
            self.assertEqual(result[4]['rows'], len(rows))
            conflict = raw_csv.iloc[[0]].copy()
            conflict['mail_sent_letters_count'] = 999
            with self.assertRaisesRegex(ValueError, 'Конфликтующие'):
                analyze(pd.concat([raw_csv, conflict]))
            self.assertEqual(analyze(raw_csv, start='2026-10-02', end='2026-10-02')[4]['rows'], 3)
            self.assertEqual(analyze(raw_csv, account='domain')[4]['users'], 2)
            with self.assertRaisesRegex(ValueError, 'account_type'):
                analyze(raw_csv.drop(columns='account_type'), account='domain')

    def test_management_privacy_and_service_charts(self):
        raw = pd.DataFrame(synthetic_rows())
        meta = {'departments': [{'id': 'dept', 'name': 'SYNTHETIC_PRIVATE_DEPARTMENT'}],
                'users': [{'id': uid, 'departmentId': 'dept', 'email': f'synthetic-{i}@example.test'}
                          for i, uid in enumerate(raw.user_id.unique())]}
        result = analyze(raw, partial=True, metadata=meta)
        result[4]['source'] = 'Локальный CSV'
        with tempfile.TemporaryDirectory() as d:
            save(result, d)
            admin = (Path(d) / 'dashboard.html').read_text(encoding='utf-8')
            management = (Path(d) / 'dashboard_management.html').read_text(encoding='utf-8')
            self.assertIn('id="matrix-data"', admin)
            self.assertNotIn('id="matrix-data"', management)
            self.assertNotIn('ORG_ID</span>', management)
            for value in [*raw.user_id, *raw.nickname, *raw.name, 'SYNTHETIC_PRIVATE_DEPARTMENT',
                          *[x['email'] for x in meta['users']]]:
                self.assertNotIn(value, management)
            for title in ['Почта · объём операций', 'Диск · операции с файлами',
                          'Телемост · события', 'Телемост · пользовательские минуты']:
                self.assertIn(title, management)
            configs = json.loads(re.search(r'const charts=(.*?);function palette', management, re.S)[1])
            for chart_id, _, _ in configs:
                self.assertIn(f'id="{chart_id}"', management)
            self.assertIn('CSV: завершённость выгрузки не подтверждена', management)

    def test_cli_local_csv_and_previous_period_without_api(self):
        import run_analytics
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            # Keep the actual notebook template but intercept kernel execution.
            (root / 'analytics.ipynb').write_bytes((run_analytics.BASE / 'analytics.ipynb').read_bytes())
            source = root / 'input.csv'
            pd.DataFrame(synthetic_rows()).to_csv(source, index=False)
            args = ['run_analytics.py', '--csv', str(source), '--previous-csv', str(source),
                    '--start', '2026-10-02', '--end', '2026-10-02']
            with patch.object(run_analytics, 'BASE', root), patch('sys.argv', args), \
                    patch.object(run_analytics, 'NotebookClient') as client, \
                    patch.object(run_analytics, 'cache_download') as download, \
                    patch.object(run_analytics, 'cached_directory') as directory, \
                    patch.object(run_analytics, 'dotenv_values', return_value={}):
                run_analytics.main()
                download.assert_not_called()
                directory.assert_not_called()
                client.return_value.execute.assert_called_once()
                nb = client.call_args.args[0]
                import ast
                params = ast.literal_eval(nb.cells[1].source.split('=', 1)[1])
                self.assertEqual(params['source'], 'Локальный CSV')
                self.assertIsNone(params['org_id'])
                self.assertEqual(params['previous_start'], '2026-10-01')
                self.assertEqual(params['previous_end'], '2026-10-01')
                self.assertEqual(params['previous_paths'], [str(source.resolve())])


def synthetic_rows():
    rows = []
    for i, uid in enumerate(['123456789012345678901', '123456789012345678902', '123456789012345678903']):
        for day in ['2026-10-01', '2026-10-02']:
            row = dict(date=day, user_id=uid, is_enabled=i != 2, account_type='domain' if i < 2 else 'portal',
                       name=f'SYNTHETIC_PRIVATE_NAME_{i}', nickname=f'SYNTHETIC_PRIVATE_LOGIN_{i}')
            row.update({c: 0 for c in METRICS})
            row.update({f'{s}_last_usage_date': None for s in ['mail', 'disk', 'telemost']})
            if i == 0:
                row['mail_sent_letters_count'] = 2
            rows.append(row)
    return rows


if __name__ == '__main__':
    unittest.main()
