"""Local daily user statistics CSV import; never performs network requests."""
import csv
import io
import re
from datetime import datetime
from pathlib import Path
import pandas as pd

REQUIRED = {'date', 'user_id', 'is_enabled'}
NULLS = {'', 'null', 'none', 'nan', 'na', 'n/a'}
BOOL = {'true': True, 'false': False, '1': True, '0': False, 'да': True, 'нет': False}

def missing(value):
    return value.strip().casefold() in NULLS

def load_csv(path):
    path = Path(path)
    raw = path.read_bytes()
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        text = raw.decode('utf-16')
    else:
        try: text = raw.decode('utf-8-sig')
        except UnicodeDecodeError: text = raw.decode('cp1251')
    if '\x00' in text: raise ValueError(f'{path.name}: неизвестная кодировка CSV')
    candidates = []
    for sep in (';', ',', '\t'):
        reader = csv.reader(io.StringIO(text, newline=''), delimiter=sep, strict=True)
        try: header = next(reader)
        except (StopIteration, csv.Error): continue
        header = [x.strip().lower() for x in header]
        if REQUIRED <= set(header): candidates.append((sep, header))
    if len(candidates) != 1:
        raise ValueError(f'{path.name}: ожидается дневная статистика пользователей с полями date, user_id, is_enabled. Не найден однозначный разделитель. Агрегированный CSV не подходит.')
    sep, header = candidates[0]
    if len(set(header)) != len(header) or '' in header: raise ValueError(f'{path.name}: повторяющиеся или пустые заголовки')
    rows = []
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=sep, strict=True)
    next(reader)
    for row in reader:
        line = reader.line_num
        if not row or all(not x.strip() for x in row): continue
        if len(row) != len(header): raise ValueError(f'{path.name}: строка {line}: неверное количество полей')
        record = {}
        for key, val in zip(header, row):
            v = val.strip()
            if key == 'user_id':
                if not re.fullmatch(r'[0-9]+', v): raise ValueError(f'{path.name}: строка {line}: UID должен быть целым числом в текстовом виде; экспоненциальная запись и округление Excel недопустимы')
                record[key] = v
            elif key == 'date' or key.endswith('_last_usage_date'):
                if missing(v) and key != 'date': record[key] = None; continue
                for fmt in ('%Y-%m-%d', '%d.%m.%Y'):
                    try: record[key] = datetime.strptime(v, fmt).date().isoformat(); break
                    except ValueError: pass
                else: raise ValueError(f'{path.name}: строка {line}: неверная дата в {key}')
            elif key in ('is_enabled', 'is_admin', 'is_manager'):
                if missing(v): record[key] = None
                elif v.casefold() in BOOL: record[key] = BOOL[v.casefold()]
                else: raise ValueError(f'{path.name}: строка {line}: неверное логическое значение {key}')
            elif key.startswith(('mail_', 'disk_', 'telemost_')) and (key.endswith('_count') or key.endswith('_minutes')):
                if missing(v): record[key] = None; continue
                if not re.fullmatch(r'[0-9]+(?:[.,][0-9]+)?', v): raise ValueError(f'{path.name}: строка {line}: неверное число {key}')
                n = v.replace(',', '.')
                record[key] = float(n) if '.' in n else int(n)
            elif key == 'account_type': record[key] = None if missing(v) else v.lower()
            else: record[key] = None if not v else v
        rows.append(record)
    if not rows: raise ValueError(f'{path.name}: CSV не содержит записей')
    return pd.DataFrame.from_records(rows)
