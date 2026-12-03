from pathlib import Path
from getpass import getpass
import os
p = Path(__file__).with_name('.env')
if p.exists(): raise SystemExit('.env уже существует')
org = input('ORG_ID: ').strip()
token = getpass('OAUTH_TOKEN: ').strip()
if not org.isascii() or not org.isdigit() or not token or any(c.isspace() for c in token): raise SystemExit('Некорректные параметры')
with os.fdopen(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as f:
    f.write(f'ORG_ID={org}\nOAUTH_TOKEN={token}\n')
print('Настройки сохранены')
