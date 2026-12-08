import argparse, csv, json, os, sys
from datetime import date, datetime, timedelta
from pathlib import Path
from dotenv import dotenv_values
import nbformat
from nbclient import NotebookClient
from cache_store import cache_download, cached_directory

BASE=Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(description='Y360 Analytics'); p.add_argument('--compare',action='store_true',help='Выгрузить предыдущий период той же длины (API)'); p.add_argument('--previous-json',nargs='+',type=Path,help='JSON предыдущего периода'); p.add_argument('--json',nargs='+',type=Path); p.add_argument('--csv',nargs='+',type=Path,help='Локальный CSV дневной статистики пользователей'); p.add_argument('--previous-csv',nargs='+',type=Path,help='CSV предыдущего периода'); p.add_argument('--start'); p.add_argument('--end'); p.add_argument('--directory',action='store_true'); p.add_argument('--account',choices=['all','domain','portal'],default='all'); p.add_argument('--parquet',action='store_true',help='Дополнительно сохранить очищенные дневные данные в Parquet'); p.add_argument('--offline',action='store_true',help='Только завершённый кэш, без сети'); p.add_argument('--cache-dir',type=Path,default=BASE/'data'/'cache'); p.add_argument('--refresh-directory',action='store_true'); p.add_argument('--delay',type=float,default=1); p.add_argument('--chunk-days',type=int,default=31); args=p.parse_args()
    os.umask(0o077)
    if not 1<=args.chunk_days<=31 or not 0<=args.delay<=3600: raise ValueError('Проверьте --chunk-days и --delay')
    if sum(bool(x) for x in (args.json,args.csv,args.offline))>1: raise ValueError('Выберите один источник: --json, --csv или --offline')
    if sum(bool(x) for x in (args.compare,args.previous_json,args.previous_csv))>1: raise ValueError('Выберите один источник сравнения')
    if args.offline and args.refresh_directory: raise ValueError('Несовместимые параметры')
    os.environ['Y360_REQUEST_DELAY']=str(args.delay)
    import logging
    log=BASE/'data'/'logs'; log.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(filename=log/'api.log',level=logging.WARNING,encoding='utf-8',format='%(message)s')
    files=args.json or args.csv; live=False
    if not files and args.offline: live=True
    elif not files:
        mode=input('1 — API; 2 — локальный JSON; 3 — локальный CSV; 4 — локальный кэш: ').strip()
        if mode=='2': files=[Path(input('Путь к JSON: ').strip().strip('"\'')).expanduser()]
        elif mode=='3': files=[Path(input('Путь к CSV: ').strip().strip(chr(34)+chr(39))).expanduser()]
        elif mode=='4': live=True; args.offline=True
        elif mode=='1': live=True
        else: raise ValueError('Некорректный режим')
    if args.offline and args.refresh_directory: raise ValueError('Несовместимые параметры')
    config=dotenv_values(BASE/'.env'); org=os.getenv('ORG_ID') or config.get('ORG_ID'); token=os.getenv('OAUTH_TOKEN') or config.get('OAUTH_TOKEN')
    start=args.start; end=args.end; stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f'); report=BASE/'reports'/stamp; report.mkdir(parents=True,exist_ok=False)
    if live:
        if not org or (not token and not args.offline): raise ValueError('Запустите setup_env.py или задайте ORG_ID и OAUTH_TOKEN')
        start=date.fromisoformat(start or input('Начало YYYY-MM-DD: ')); end=date.fromisoformat(end or input('Конец YYYY-MM-DD: '))
        if start>end or end>=date.today(): raise ValueError('Проверьте период; окончание не позже вчерашнего дня')
        files=cache_download(org,token,start,end,args.cache_dir,args.offline,chunk_days=args.chunk_days); start=str(start); end=str(end)
    files=[str(Path(f).expanduser().resolve(strict=True)) for f in files]
    if args.csv and any(Path(f).suffix.lower()!='.csv' for f in files): raise ValueError('--csv ожидает файлы с расширением .csv')
    csv_mode=any(Path(f).suffix.lower()=='.csv' for f in files)
    if csv_mode:
        from csv_input import load_csv
        for f in files: load_csv(f)
    metadata=None
    if args.directory:
        if not live: raise ValueError('--directory доступен только в API режиме, чтобы не смешать организации')
        metadata=cached_directory(org,token,args.cache_dir,args.offline,args.refresh_directory); (report/'directory.json').write_text(json.dumps(metadata,ensure_ascii=False),encoding='utf-8')
    previous_files=[]; previous_start=None; previous_end=None
    if args.compare or args.previous_json or args.previous_csv:
        if not start or not end: raise ValueError('Для сравнения задайте --start и --end')
        a,b=date.fromisoformat(str(start)),date.fromisoformat(str(end)); previous_end=a-timedelta(days=1); previous_start=previous_end-(b-a)
        if args.compare:
            if not live: raise ValueError('--compare доступен только в API режиме; для локальных файлов используйте --previous-json или --previous-csv')
            previous_files=cache_download(org,token,previous_start,previous_end,args.cache_dir,args.offline,chunk_days=args.chunk_days)
        else: previous_files=args.previous_json or args.previous_csv
    params={'org_id':org if live else None,'source':('Локальный кэш' if args.offline else 'API / локальный кэш') if live else ('Локальный CSV' if csv_mode else 'Локальный JSON'),'previous_paths':[str(Path(f).expanduser().resolve(strict=True)) for f in previous_files],'previous_start':str(previous_start) if previous_start else None,'previous_end':str(previous_end) if previous_end else None,'paths':files,'start':start,'end':end,'account':args.account,'metadata_path':str(report/'directory.json') if metadata is not None else None,'report':str(report),'parquet':args.parquet}
    nb=nbformat.read(BASE/'analytics.ipynb',as_version=4); nb.cells[1].source='PARAMS = '+repr(params)
    client=NotebookClient(nb,timeout=600,kernel_name='python3',resources={'metadata':{'path':str(BASE)}}); client.execute(); nbformat.write(nb,report/'analytics.ipynb')
    print(f'Готово: {report / "dashboard.html"}\nNotebook: {report / "analytics.ipynb"}')

if __name__=='__main__':
    try: main()
    except (ValueError,RuntimeError,OSError,csv.Error) as exc: print(f'Ошибка: {exc}',file=sys.stderr); sys.exit(1)
    except KeyboardInterrupt: sys.exit(130)
