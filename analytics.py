from pathlib import Path
import json, html
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

SERVICES={
 'Почта':('mail',['mail_sent_letters_count','mail_read_letters_count','mail_replied_letters_count']),
 'Диск':('disk',['disk_uploaded_files_count','disk_file_views_count','disk_downloaded_files_count']),
 'Телемост (ВКС)':('telemost',['telemost_calls_count','telemost_conferences_count','telemost_conferences_created_count','telemost_conferences_total_time_minutes','telemost_live_streams_created_count','telemost_live_streams_count']),
 'Чаты/каналы (создание)':(None,['telemost_chats_created_count','telemost_channels_created_count'])}
METRICS=list(dict.fromkeys([x for _,cols in SERVICES.values() for x in cols]+['mail_received_letters_count']))
LABELS=list(SERVICES)

def load(paths):
    frames=[]; partial=False
    for p in paths:
        if Path(p).suffix.lower()=='.csv':
            from csv_input import load_csv
            frames.append(load_csv(p)); partial=True; continue
        obj=json.loads(Path(p).read_text(encoding='utf-8-sig'))
        if not isinstance(obj.get('items'),list): raise ValueError(f'Нет items: {p}')
        frames.append(pd.DataFrame(obj['items'])); partial=bool(obj.get('iteration_key')) or any(Path(x).suffix.lower()=='.csv' for x in paths)
    if not frames: raise ValueError('Нет файлов')
    return pd.concat(frames,ignore_index=True),partial

def analyze(raw,start=None,end=None,partial=False,metadata=None,account='all'):
    if raw.empty: raise ValueError('Пустая статистика')
    d=raw.copy(); required={'date','user_id','is_enabled'}
    if not required<=set(d): raise ValueError('Нет обязательных полей: '+str(required-set(d)))
    if d.user_id.isna().any(): raise ValueError('Пустые UID')
    d['user_id']=d.user_id.astype(str); d['date']=pd.to_datetime(d.date,errors='raise').dt.normalize()
    start=pd.Timestamp(start or d.date.min()).normalize(); end=pd.Timestamp(end or d.date.max()).normalize()
    if start>end: raise ValueError('Начало позже конца')
    d=d[d.date.between(start,end)].copy()
    if account!='all':
        if 'account_type' not in d: raise ValueError('Для фильтра по типу аккаунта требуется поле account_type')
        d=d[d.account_type.eq(account)].copy()
    if d.empty: raise ValueError('Нет записей в выбранном периоде')
    before=len(d); d=d.drop_duplicates(); duplicates=before-len(d)
    if d.duplicated(['user_id','date']).any(): raise ValueError('Конфликтующие записи на UID и дату')
    d=d.sort_values(['user_id','date']); days=(end-start).days+1
    absent=[]
    for c in METRICS:
        if c not in d: absent.append(c); d[c]=np.nan
        d[c]=pd.to_numeric(d[c],errors='coerce'); d.loc[d[c]<0,c]=np.nan
    for name,(prefix,cols) in SERVICES.items():
        positive=d[cols].gt(0).any(axis=1); known=d[cols].notna().all(axis=1)
        if prefix:
            c=prefix+'_last_usage_date'
            if c not in d: absent.append(c); d[c]=pd.NaT; known &= False
            supplied=d[c].notna(); last=pd.to_datetime(d[c],errors='coerce').dt.normalize()
            known &= ~(supplied & (last.isna() | last.gt(d.date)))
            # last_usage Телемоста может включать чаты: не приписываем его ВКС без счётчика.
            if prefix!='telemost': positive |= last.eq(d.date)
            d[c]=last.where(last.le(d.date))
        d[name]=pd.Series(pd.NA,index=d.index,dtype='boolean'); d.loc[known,name]=False; d.loc[positive,name]=True
    # Общая активность: также отдельный признак last_usage Телемоста без атрибуции.
    positive=d[LABELS].fillna(False).any(axis=1) | d.telemost_last_usage_date.eq(d.date)
    known=d[LABELS].notna().all(axis=1) & ('telemost_last_usage_date' not in absent)
    d['active']=pd.Series(pd.NA,index=d.index,dtype='boolean'); d.loc[known,'active']=False; d.loc[positive,'active']=True
    g=d.groupby('user_id',sort=False); u=g.tail(1).set_index('user_id')[[c for c in ['nickname','name','account_type','is_enabled'] if c in d]].copy()
    u['known_days']=g.active.count(); u['active_workdays']=d.loc[d.date.dt.dayofweek.lt(5)&d.active.eq(True).fillna(False)].groupby('user_id').size().reindex(u.index,fill_value=0); u['known_workdays']=d.loc[d.date.dt.dayofweek.lt(5)].groupby('user_id').active.count().reindex(u.index,fill_value=0); u['last_active_date']=d.loc[d.active.eq(True).fillna(False)].groupby('user_id').date.max(); u['observed_days']=g.size(); u['active_days']=g.active.sum(); u['coverage_pct']=100*u.observed_days/days
    for name in LABELS+['active']:
        yes=g[name].sum().gt(0); full=g[name].count().eq(days)&g.size().eq(days)
        u[name]=pd.Series(pd.NA,index=u.index,dtype='boolean'); u.loc[full & ~yes,name]=False; u.loc[yes,name]=True
    u['services_used']=u[LABELS].fillna(False).sum(axis=1)
    u['status']='Недостаточно данных'; u.loc[u.active.eq(False).fillna(False),'status']='Нет активности'; u.loc[u.active.eq(True).fillna(False),'status']='Активен'; u.loc[~u.is_enabled.isin([True,False]),'status']='Недостаточно данных'; u.loc[u.is_enabled.eq(False),'status']='Отключён'
    for c in METRICS: u[c]=g[c].sum(min_count=1)
    for p in ['mail','disk','telemost']: u[p+'_last_usage_date']=g[p+'_last_usage_date'].max()
    if metadata:
        deps={str(x['id']):x.get('name','') for x in metadata['departments']}; users={str(x['id']):x for x in metadata['users']}
        u['email']=pd.Series({uid:users.get(uid,{}).get('email','') for uid in u.index})
        u['department']=pd.Series({uid:deps.get(str(users.get(uid,{}).get('departmentId')),'Не определено') for uid in u.index})
        u['directory_match']=[('UID отсутствует в текущем Directory' if uid not in users else 'Подразделение не определено' if str(users[uid].get('departmentId')) not in deps else 'Сопоставлен') for uid in u.index]
    daily=d.groupby('date')[LABELS+['active']].sum().reindex(pd.date_range(start,end)); daily['observed']=d.groupby('date').size(); daily.index.name='date'
    enabled=u[u.is_enabled.eq(True)].copy(); services=pd.DataFrame({'service':LABELS,'active':[int(enabled[x].sum()) for x in LABELS],'unknown':[int(enabled[x].isna().sum()) for x in LABELS]}); services['no_activity']=len(enabled)-services.active-services.unknown
    quality={'rows':len(d),'users':len(u),'days':days,'duplicates_removed':duplicates,'missing_user_days':int(len(u)*days-len(d)),'missing_fields':', '.join(absent),'partial_source':partial,'observed_enabled':len(enabled)}
    quality['account']=account
    if metadata is not None:
        current=[x for x in metadata['users'] if account=='all' or x.get('accountType')==account or x.get('account_type')==account]
        missing=[x for x in current if str(x['id']) not in u.index]
        quality['directory_without_statistics']=len(missing)
        quality['directory_total']=len(current)
        u.attrs['directory_missing']=missing
    return d,u,daily,services,quality,start,end

def charts(result):
    d,u,daily,s,q,start,end=result; enabled=u[u.is_enabled.eq(True)]; figs=[]
    def add(f): f.update_layout(template='plotly_white',margin=dict(l=65,r=30,t=65,b=110),font=dict(size=13),legend=dict(orientation='h',y=-0.28,x=0),height=f.layout.height or 450); figs.append(f)
    counts=u.status.value_counts().rename_axis('Статус').reset_index(name='Пользователи'); add(px.pie(counts,names='Статус',values='Пользователи',hole=.55,title='Статус наблюдаемых аккаунтов'))
    add(px.bar(s,x='service',y=['active','no_activity','unknown'],barmode='stack',title='Востребованность · включённые наблюдаемые аккаунты',labels={'service':'Сервис','value':'Пользователи','variable':'Статус'}))
    add(px.line(daily.reset_index(),x='date',y=LABELS+['active'],title='Ежедневная активность · наблюдаемый минимум',labels={'value':'Уникальные пользователи','date':'Дата'}))
    add(px.line(daily.reset_index(),x='date',y='observed',title='Покрытие: наблюдаемые пользователи в день'))
    add(px.histogram(enabled,x='services_used',title='Количество используемых групп сервисов',labels={'services_used':'Группы сервисов'}))
    if len(enabled):
        sample=enabled.sort_values('services_used',ascending=False).head(100); matrix=sample[LABELS].astype('Float64').fillna(-1).astype(float)
        add(go.Figure(go.Heatmap(z=matrix.values,x=LABELS,y=['UID '+str(x) for x in sample.index],zmin=-1,zmax=1,colorscale=[[0,'#aab4c0'],[.49,'#aab4c0'],[.5,'#e9eef4'],[.74,'#e9eef4'],[.75,'#00876c'],[1,'#00876c']],colorbar=dict(tickvals=[-1,0,1],ticktext=['Нет данных','Нет активности','Активен']))).update_layout(title='Матрица активности сотрудников · до 100 строк',yaxis=dict(type='category',autorange='reversed',automargin=True),height=max(350,min(1100,110+len(sample)*20))))
        overlap=[[int((enabled[a].fillna(False)&enabled[b].fillna(False)).sum()) for b in LABELS] for a in LABELS]; add(go.Figure(go.Heatmap(z=overlap,x=LABELS,y=LABELS,colorscale='Blues')).update_layout(title='Пересечение аудиторий · подтверждённые пользователи'))
    for title,cols in [('Почта · объём операций',[c for c in METRICS if c.startswith('mail_')]),('Диск · операции с файлами',[c for c in METRICS if c.startswith('disk_')]),('Телемост · события',[c for c in METRICS if c.startswith('telemost_') and 'minutes' not in c]),('Телемост · пользовательские минуты',['telemost_conferences_total_time_minutes'])]:
        totals=d.groupby('date')[cols].sum(min_count=1).reset_index(); add(px.line(totals,x='date',y=cols,title=title,labels={'value':'Минуты' if 'минуты' in title else 'Количество','date':'Дата'}))
    # Календарь: число активных по дню недели и неделе, пропуски остаются пустыми.
    cal=daily[['active']].reset_index(); cal['week']=cal.date.dt.to_period('W-SUN').astype(str); cal['weekday']=cal.date.dt.dayofweek; pivot=cal.pivot(index='weekday',columns='week',values='active').reindex(range(7)); add(go.Figure(go.Heatmap(z=pivot.values,x=pivot.columns.tolist(),y=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'],colorscale='Blues')).update_layout(title='Календарь наблюдаемой активности'))
    active=d[d.active.eq(True).fillna(False)]; windows=[]
    for t in pd.date_range(start,end):
        row={'date':t}
        for n in (7,30): row[f'{n} дней']=active.loc[active.date.between(t-pd.Timedelta(days=n-1),t),'user_id'].nunique() if t-start>=pd.Timedelta(days=n-1) else np.nan
        windows.append(row)
    add(px.line(pd.DataFrame(windows),x='date',y=['7 дней','30 дней'],title='WAU / MAU · наблюдаемые уникальные пользователи'))
    if 'account_type' in u: add(px.bar(u.reset_index().groupby(['account_type','status']).size().reset_index(name='count'),x='account_type',y='count',color='status',title='Типы аккаунтов и активность'))
    if 'department' in u: add(px.bar(u.reset_index().groupby(['department','status']).size().reset_index(name='count'),x='department',y='count',color='status',title='Подразделения · текущий снимок Directory'))
    inactivity=[]
    for n in (7,14,30,60,90):
        if (end-start).days+1<n: continue
        w=d[d.date.gt(end-pd.Timedelta(days=n))]; g=w.groupby('user_id'); yes=g.active.sum().gt(0).reindex(enabled.index,fill_value=False); full=g.active.count().eq(n).reindex(enabled.index,fill_value=False); inactivity.append({'window':str(n),'inactive':int((full&~yes).sum()),'unknown':int((~full&~yes).sum()),'active':int(yes.sum())})
    if inactivity: add(px.bar(pd.DataFrame(inactivity),x='window',y=['active','inactive','unknown'],barmode='stack',title='Неактивность за последние N дней',labels={'window':'Дни','value':'Пользователи'}))
    return figs

def save(result,folder,figs=None,previous=None):
    d,u,daily,s,q,start,end=result; folder=Path(folder); folder.mkdir(parents=True,exist_ok=True)
    def csv(frame,name): frame.to_csv(folder/name,sep=';',encoding='utf-8-sig')
    csv(u,'user_statistics.csv'); csv(u[u.status.eq('Нет активности')],'inactive_users.csv'); csv(u[u.status.eq('Недостаточно данных')],'unknown_users.csv'); csv(s,'service_statistics.csv'); csv(daily,'daily_statistics.csv'); csv(pd.DataFrame([q]),'data_quality.csv')
    if 'department' in u: csv(u.groupby(['department','status']).size().rename('users'),'department_statistics.csv')
    figs=charts(result) if figs is None else figs
    count=u.status.value_counts(); cards=''.join(f'<div class="k"><small>{html.escape(str(k))}</small><strong>{v}</strong></div>' for k,v in count.items()); warning='CSV: полнота выгрузки не подтверждена; выводы относятся только к наблюдаемым аккаунтам.' if q.get('source')=='Локальный CSV' else 'НЕПОЛНАЯ ВЫГРУЗКА: выводы относятся только к наблюдаемым аккаунтам.' if q['partial_source'] else 'Охват ограничен аккаунтами, возвращёнными API; пропуски не считаются нулями.'
    body=''.join('<section>'+f.to_html(full_html=False,include_plotlyjs=False,config={'responsive':True})+'</section>' for f in figs)
    page=f'''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Y360 Analytics</title><style>body{{font:16px system-ui;background:#f0f3f8;color:#182538;margin:0;padding:24px}}main{{max-width:1300px;margin:auto}}.cards{{display:flex;flex-wrap:wrap;gap:12px}}.k,section{{background:white;border-radius:12px;padding:18px;margin:12px 0}}.k{{flex:1;min-width:150px}}strong{{display:block;font-size:30px}}.warning{{background:#fff3d4;padding:15px;border-radius:8px}}small{{color:#52657a}}</style><script>{get_plotlyjs()}</script><main><h1>Яндекс 360 · аналитика использования</h1><p>{start.date()} — {end.date()} · {q['users']} наблюдаемых аккаунтов · {q['rows']} записей</p><p class="warning">{warning} Пропущено пользовательских дней: {q['missing_user_days']} (относительно полного календаря; возможны изменения состава).</p><div class="cards">{cards}</div><p>Полученные письма не считаются действием пользователя. Чаты/каналы: только создание. ВКС: счётчики; общая активность дополнительно учитывает дату использования Телемоста. Неактивность не равна отсутствию входов.</p>{body}<p>Источник: API Яндекс 360 / локальные JSON и CSV. Графики отражают наблюдаемые данные.</p></main></html>'''
    from dashboard_design import redesign
    from insights import enrich, anonymous, user_details
    details=user_details(result)
    for key in details.columns: u[key]=details[key]
    csv(u,'user_statistics.csv')
    if 'directory_missing' in u.attrs: csv(pd.DataFrame([{k:x.get(k) for k in ('id','email','nickname','departmentId','isEnabled')} for x in u.attrs['directory_missing']],columns=['id','email','nickname','departmentId','isEnabled']),'directory_without_statistics.csv')
    from upgrades import classify
    rows=[]
    for uid,r in u[u.is_enabled.eq(True)].iterrows():
        rows.append(dict(uid=str(uid),login=str(r.get('email') or r.get('nickname') or ''),name=str(r.get('name') or ''),department=str(r.get('department') or ''),status=r.status,active_days=int(r.active_days),observed_days=int(r.observed_days),known_days=int(r.known_days),last_active=str(r.last_active_date.date()) if pd.notna(r.last_active_date) else '',regularity=r.regularity,weekday_regularity=classify(r.active_workdays,r.known_workdays,len(pd.bdate_range(start,end))),workdays=int(r.active_workdays),known_workdays=int(r.known_workdays),metrics={c:None if pd.isna(r[c]) else float(r[c]) for c in METRICS},values=[-1 if pd.isna(r[x]) else int(r[x]) for x in LABELS]))
    rendered=enrich(redesign(page,rows),result,previous)
    rendered=rendered.replace('Y360 Analytics v2.4','Y360 Analytics v2.4.1').replace('Y360 ANALYTICS / 2.4','Y360 ANALYTICS / 2.4.1')
    (folder/'dashboard.html').write_text(rendered,encoding='utf-8')
    (folder/'dashboard_management.html').write_text(anonymous(rendered),encoding='utf-8')
    return figs
