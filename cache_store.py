"""Persistent, org-scoped page cache. Only terminal cursor chains count as complete."""
import json, os, time
from pathlib import Path
from datetime import date, timedelta
from contextlib import contextmanager
from export_statistics import BASE, get, directory
import requests


def atomic(path, obj):
    path=Path(path); tmp=path.with_suffix(path.suffix+'.tmp')
    with tmp.open('w',encoding='utf-8') as f:
        json.dump(obj,f,ensure_ascii=False); f.flush(); os.fsync(f.fileno())
    os.replace(tmp,path)

@contextmanager
def lock(root):
    root.mkdir(parents=True,exist_ok=True)
    p=root/'.lock'
    try: p.mkdir()
    except FileExistsError: raise RuntimeError(f'Кэш занят: {p}. После аварийного завершения удалите пустой .lock только убедившись, что другой процесс не работает.')
    try: yield
    finally: p.rmdir()


def dates(a,b):
    while a<=b:
        yield a; a+=timedelta(days=1)


def cache_download(org,token,start,end,root,offline=False,chunk_days=31):
    if not str(org).isascii() or not str(org).isdigit(): raise ValueError('Некорректный ORG_ID')
    root=Path(root)/str(org); stats=root/'statistics'; stats.mkdir(parents=True,exist_ok=True)
    with lock(root):
        covered={}; completed=[]; fetched=0
        for m in sorted(stats.glob('*/manifest.json')):
            obj=json.loads(m.read_text(encoding='utf-8')); a,b=map(date.fromisoformat,(obj['start'],obj['end']))
            if obj.get('complete') is True:
                paths=[m.parent/x for x in obj['pages']]
                if not paths or not all(p.is_file() for p in paths) or json.loads(paths[-1].read_text(encoding='utf-8')).get('iteration_key'): raise RuntimeError(f'Повреждён кэш: {m}')
                completed.append((a,b,paths))
                for day in dates(max(a,start),min(b,end)): covered[day]=True
        missing=[x for x in dates(start,end) if x not in covered]
        if offline and missing: raise RuntimeError(f'Нет завершённого кэша для {len(missing)} дней; первый: {missing[0]}')
        with requests.Session() as s:
            s.headers.update({'Authorization':f'OAuth {token or ""}','Accept':'application/json'})
            while missing:
                a=missing.pop(0); b=a
                while missing and missing[0]==b+timedelta(days=1) and (b-a).days+1<chunk_days: b=missing.pop(0)
                folder=stats/f'{a}_{b}'; folder.mkdir(exist_ok=True); m=folder/'manifest.json'
                state=json.loads(m.read_text(encoding='utf-8')) if m.exists() else {'start':str(a),'end':str(b),'pages':[],'cursor':None,'seen':[],'complete':False}
                if not all((folder/p).is_file() for p in state['pages']): raise RuntimeError('Повреждена контрольная точка')
                atomic(m,state)
                while not state['complete']:
                    params={'start_date':str(a),'end_date':str(b)}
                    if state['cursor']: params['iteration_key']=state['cursor']
                    i=len(state['pages'])+1
                    obj=get(s,f'{BASE}/{org}/users/statistics',params,context=f'страница {i}')
                    if not isinstance(obj.get('items'),list): raise ValueError('Нет массива items')
                    cursor=obj.get('iteration_key')
                    if cursor and (not isinstance(cursor,str) or cursor in state['seen']): raise RuntimeError('Повторный или некорректный iteration_key')
                    name=f'{i:06}.json'; atomic(folder/name,obj)
                    state['pages'].append(name); state['cursor']=cursor; state['complete']=not bool(cursor)
                    if cursor: state['seen'].append(cursor)
                    atomic(m,state); fetched+=1
                    print(f'{a} — {b}, страница {i}: {len(obj["items"])} строк',flush=True)
                completed.append((a,b,[folder/x for x in state['pages']]))
        # Only include completed ranges intersecting the requested interval.
        paths=[p for a,b,pp in completed if a<=end and b>=start for p in pp]
        print(f'Кэш: {len(paths)} страниц; новых запросов статистики: {fetched}',flush=True)
        return paths


def cached_directory(org,token,root,offline=False,refresh=False,max_age=86400):
    if not str(org).isascii() or not str(org).isdigit(): raise ValueError('Некорректный ORG_ID')
    root=Path(root)/str(org); p=root/'directory.json'
    with lock(root):
        if p.exists() and not refresh and (offline or time.time()-p.stat().st_mtime<max_age):
            print('Directory: локальный снимок'); return json.loads(p.read_text(encoding='utf-8'))
        if offline: raise RuntimeError('Нет локального снимка Directory')
        obj=directory(org,token); atomic(p,obj); return obj
