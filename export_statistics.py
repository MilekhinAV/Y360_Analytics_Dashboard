import json, time
from datetime import date, timedelta
from pathlib import Path
import requests

BASE='https://cloud-api.yandex.net/v1/directory/organizations'

def get(session, url, params, context=''):
    import os, logging
    from datetime import datetime, timezone
    from email.utils import parsedate_to_datetime
    delay=float(os.environ.get('Y360_REQUEST_DELAY','1'))
    if not 0<=delay<=3600: raise ValueError('Некорректная задержка')
    for i in range(5):
        time.sleep(delay)
        try:
            r=session.get(url, params=params, timeout=(15,120), allow_redirects=False)
        except (requests.Timeout, requests.ConnectionError):
            if i==4: raise RuntimeError('Не удалось подключиться к API: '+url) from None
            time.sleep(2**i); continue
        if r.status_code!=200:
            safe={k:('[скрыт]' if k=='iteration_key' else v) for k,v in params.items()}
            headers={k:v for k,v in r.headers.items() if k.lower() in ('retry-after','x-request-id','x-trace-id','request-id','trace-id','x-yandex-request-id','date') or 'ratelimit' in k.lower()}
            body=r.text[:8000]; auth=session.headers.get('Authorization',''); secret=auth.partition(' ')[2]
            if secret: body=body.replace(secret,'[скрыт]')
            if params.get('iteration_key'): body=body.replace(str(params['iteration_key']),'[скрыт]')
            msg=f'{datetime.now(timezone.utc).isoformat()} HTTP {r.status_code} GET {url} {safe} {context}; headers={headers}; body={body}'
            logging.warning(msg)
            if r.status_code in (429,500,502,503,504) and i<4:
                wait=r.headers.get('Retry-After',''); seconds=0
                try: seconds=int(wait) if wait.isdigit() else max(0,(parsedate_to_datetime(wait)-datetime.now(timezone.utc)).total_seconds())
                except (ValueError,TypeError,OverflowError): pass
                if seconds>300: raise RuntimeError(msg+'; длительный Retry-After, повторите позднее')
                time.sleep(max(2**i,seconds)); continue
            raise RuntimeError(msg)
        data=r.json()
        if not isinstance(data,dict): raise ValueError('Ответ API не объект')
        return data
    raise RuntimeError('Исчерпаны попытки')

def download(org, token, start, end, folder, chunk_days=31):
    if not str(org).isascii() or not str(org).isdigit(): raise ValueError('Некорректный ORG_ID')
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=False)
    pages=[]
    with requests.Session() as session:
        session.headers.update({'Authorization':f'OAuth {token}','Accept':'application/json'})
        a=start
        while a<=end:
            b=min(end,a+timedelta(days=chunk_days-1)); cursor=None; seen=set(); i=0
            while True:
                params={'start_date':a.isoformat(),'end_date':b.isoformat()}
                if cursor: params['iteration_key']=cursor
                obj=get(session,f'{BASE}/{org}/users/statistics',params)
                if not isinstance(obj.get('items'),list): raise ValueError('Нет массива items')
                i+=1; path=folder/f'{a}_{b}_{i:06}.json'; path.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf-8'); pages.append(path)
                print(f'{a} — {b}, страница {i}: {len(obj["items"])} строк',flush=True)
                cursor=obj.get('iteration_key')
                if not cursor: break
                if not isinstance(cursor,str) or cursor in seen: raise RuntimeError('Некорректный или повторный iteration_key')
                seen.add(cursor)
            a=b+timedelta(days=1)
    (folder/'manifest.json').write_text(json.dumps({'start':str(start),'end':str(end),'complete':True,'pages':[p.name for p in pages]}),encoding='utf-8')
    return pages

def directory(org,token):
    # Проверенный Directory API v1 (отдельные права).
    result={}
    with requests.Session() as s:
        s.headers.update({'Authorization':f'OAuth {token}','Accept':'application/json'})
        for endpoint,key in [('users','users'),('departments','departments')]:
            rows=[]; page=1
            while True:
                obj=get(s,f'https://api360.yandex.net/directory/v1/org/{org}/{endpoint}',{'page':page,'perPage':100})
                batch=obj.get(key)
                if not isinstance(batch,list): raise ValueError(f'Нет {key}')
                rows.extend(batch)
                if page>=obj.get('pages',page if len(batch)<100 else page+1): break
                if not batch: raise RuntimeError('Пустая промежуточная страница Directory')
                page+=1
            if len({str(x['id']) for x in rows})!=len(rows): raise ValueError('Дубликаты Directory')
            result[key]=rows
    return result
