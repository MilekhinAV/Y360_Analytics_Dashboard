"""Additional local report sections. No network or new dependencies."""
import html, json, re
import pandas as pd
from pathlib import Path
from dashboard_design import COLORS
E=html.escape

def user_details(result):
    d,u,daily,s,q,start,end=result
    out=pd.DataFrame(index=u.index)
    out['regularity']='Недостаточно данных'
    for uid,r in u.iterrows():
        if r['status']=='Отключён': out.loc[uid,'regularity']='Отключён'; continue
        if r.known_days!=q['days']: continue
        p=r.active_days/q['days']
        out.loc[uid,'regularity']='Без активности' if p==0 else 'Ежедневные (80–100%)' if p>=.8 else 'Регулярные (40–<80%)' if p>=.4 else 'Периодические (10–<40%)' if p>=.1 else 'Эпизодические (<10%)'
    return out

def card(title,body): return f'<article class="panel"><h2>{E(title)}</h2>{body}</article>'
def metric(label,value): return f'<div class="between"><span>{E(label)}</span><b>{E(str(value))}</b></div>'
def fmt(v): return 'Нет данных' if pd.isna(v) else f'{v:,.0f}'.replace(',',' ')
def pct(n,d): return f'{100*n/d:.1f}%' if d else '—'
def enrich(page,result,previous=None):
    d,u,daily,s,q,start,end=result
    from analytics import LABELS
    enabled=u[u.is_enabled.eq(True)]; n=len(enabled); active=int(enabled.active.sum()); total=len(u)
    counts=enabled.status.value_counts(); cards=metric('Активные',f'{active} из {n} · {pct(active,n)}')
    # Replace original percentages; unknown account state is not treated as enabled.
    for k,color in COLORS.items():
        count=int(u.status.eq(k).sum()); numerator=count if k=='Отключён' else int(counts.get(k,0)); den=total if k=='Отключён' else n
        label='от наблюдаемых' if k=='Отключён' else 'от включённых'
        pattern=r'(<small>'+re.escape(k)+r'</small><b[^>]*>)[^<]*</b><small>[^<]*</small>'
        page=re.sub(pattern,lambda m:m[1]+f'{numerator}</b><small>{numerator} из {den} · {pct(numerator,den)} {label}</small>',page,count=1)
    expected=total*q['days']; observed=q['rows']; quality=metric('Получено записей',fmt(observed))+metric('Условно ожидается',fmt(expected))+metric('Отсутствует',fmt(q['missing_user_days']))+f'<div class="stack"><span style="width:{100*observed/max(expected,1)}%;background:#219653">{pct(observed,expected)}</span></div><p>Ориентир: все наблюдаемые UID × календарные дни. Изменения состава организации могут объяснять пропуски; это не оценка успешности запросов API.</p>'
    if 'directory_match' in u:
        quality+='<h3>Текущий Directory</h3>'+''.join(metric(str(k),v) for k,v in u.directory_match.value_counts().items())+'<small>Отсутствие UID в текущем Directory не доказывает удаление. Подразделение относится к текущему снимку.</small>'
        quality+=metric('Directory без статистики',q.get('directory_without_statistics','—'))+ '<small>Список в directory_without_statistics.csv; отсутствие статистики не равно неактивности. При фильтре типа аккаунта учитываются только записи с известным типом.</small>'
    else: quality+='<p>Directory не подключён — сопоставление не проверялось.</p>'
    top=s.sort_values('active',ascending=False).iloc[0]; multi=int(enabled.services_used.ge(2).sum()); unknown=int(counts.get('Недостаточно данных',0)); inactive=int(counts.get('Нет активности',0))
    sent=d.groupby('date').mail_sent_letters_count.sum(min_count=1); sent_total=sent.sum(min_count=1); peak=sent.max(); concentration=peak/sent_total if pd.notna(sent_total) and sent_total>0 else 0
    conclusions=[f'{top.service}: наибольшая подтверждённая аудитория ({top.active} из {n}).',f'{multi} аккаунтов используют две и более группы ({pct(multi,n)}).',f'{inactive} аккаунтов без наблюдаемой активности; {unknown} — недостаточно данных.']
    anomalies=''
    if concentration>=.3: anomalies+=metric('Концентрация отправки',f'{pct(peak,sent_total)} · {sent.idxmax():%d.%m.%Y}')+'<p>Доля одного дня в наблюдаемой отправке ≥30%. Это сигнал для проверки, не доказательство инцидента.</p>'; conclusions.append(f'На один день приходится {pct(peak,sent_total)} наблюдаемой отправки писем.')
    obs=daily.observed.dropna();
    if len(obs)>1 and obs.iloc[-1]<.8*obs.iloc[0]: anomalies+=metric('Покрытие снизилось',f'{int(obs.iloc[0])} → {int(obs.iloc[-1])}')+'<p>Сравнение первого и последнего наблюдаемого дня; возможны изменения состава.</p>'
    if pd.notna(peak) and len(sent.dropna()) >= 7:
        baseline=sent.dropna().median(); mad=(sent.dropna()-baseline).abs().median(); threshold=baseline+max(10,6*mad)
        if peak>threshold: anomalies+=metric('Пик отправки писем',f'{fmt(peak)} · {sent.idxmax():%d.%m.%Y}')+f'<p>Медиана: {fmt(baseline)}; порог: {fmt(threshold)}. Эвристика, не подтверждение инцидента.</p>'
    if not anomalies: anomalies='<p>По заданным порогам особенностей не обнаружено.</p>'
    summary=card('Ключевые выводы', '<p>'+'</p><p>'.join(map(E,conclusions))+'</p>')
    overview_sections=summary+card('Полнота наблюдений',quality)+card('Особенности использования',anomalies)
    groups={'Почта':('mail_',),'Диск':('disk_',),'Телемост (ВКС и создание чатов)':('telemost_',)}
    from dashboard_design import NAMES
    totals=[]
    for title,prefix in groups.items():
        key='Телемост (ВКС)' if title.startswith('Телемост') else title
        a=int(s.loc[s.service.eq(key),'active'].iloc[0]); b=metric('Активных включённых аккаунтов',f'{a} · {pct(a,n)}')
        for c in d.columns:
            if c.startswith(prefix) and 'average' not in c and (c.endswith('_count') or c.endswith('_minutes')): b+=metric(NAMES.get(c,c),fmt(d[c].sum(min_count=1)))
        if title.startswith('Телемост'):
            t=d['telemost_conferences_total_time_minutes']; k=d['telemost_conferences_count']; mask=t.notna() & k.gt(0); ratio=t[mask].sum()/k[mask].sum() if mask.any() else None
            b+=metric('Минут на учтённое событие ВКС (расчёт)',f'{ratio:.1f}' if ratio is not None else 'Нет данных')+'<small>Отношение сумм только строк с положительным числом событий и известным временем. Не средняя длительность уникальной встречи; семантика average API не подтверждена.</small>'
        b+='<small>Объёмы: все наблюдаемые аккаунты, включая исторические записи. Суммы счётчиков не равны числу уникальных объектов.</small>'; totals.append(card(title,b))
    from upgrades import comparison, sections, JS
    regularity=''
    comp=comparison(result,previous)
    page=page.replace('<nav>',f'<div class="grid">{overview_sections}</div><nav>',1)
    page=page.replace('</nav>','</nav><div class="grid">'+''.join(totals)+regularity+card('Сравнение с предыдущим периодом' if previous is not None else 'Сравнение равных интервалов',comp)+'</div>',1)
    page=page.replace('Y360 Analytics v2.1','Y360 Analytics v2.2').replace('Y360 ANALYTICS / 2.1','Y360 ANALYTICS / 2.2').replace('y360-v21','y360-v22')
    page=page.replace('</style>','@media print{ :root{color-scheme:light;--bg:white;--panel:white;--text:#111;--muted:#444;--border:#ccc}nav,button,.filters{display:none!important}.panel,.metric{break-inside:avoid}main{padding:0}.grid{display:block}.panel{margin-bottom:12px}} .panel .between{padding:5px 0;border-bottom:1px solid var(--border)} </style>',1)
    page=page.replace('</nav>','</nav>'+sections(result,previous),1)
    page=page.replace('</main>','</main>',1).replace('</body>', '<script>'+JS+'</script></body>',1)
    page=page.replace('Y360 Analytics v2.2','Y360 Analytics v2.4').replace('y360-v22','y360-v24').replace('Y360 ANALYTICS / 2.2','Y360 ANALYTICS / 2.4')
    page=page.replace('<button id="theme">','<button id="print-report">Печать / PDF</button><button id="theme">',1)
    page=page.replace('</style>','nav{position:sticky;top:0;z-index:20;background:var(--bg);padding:10px 0}.group{scroll-margin-top:100px} @media print{nav{position:static}.stack,.donut,.state{print-color-adjust:exact;-webkit-print-color-adjust:exact}} </style>',1)
    return page

def anonymous(page):
    # Remove entire employee matrix, including embedded JSON; no pseudonymized IDs.
    page=re.sub(r'<article class="panel wide"><h2>Матрица активности сотрудников.*?</script></article>','',page,flags=re.S)
    # Department labels may identify individuals; omit chart configs and corresponding DOM panels.
    m=re.search(r'const charts=(.*?);function palette',page,re.S)
    if m:
        charts=json.loads(m[1]); keep=[]
        for item in charts:
            id,data,layout=item
            # Department charts have x categories with names; find enclosing heading.
            pattern=r'<article class="panel chart"><h2>Подразделения[^<]*</h2>(?:(?!</article>).)*?<div id="'+re.escape(id)+r'"></div></article>'
            if re.search(pattern,page,re.S) or any(t.get('hovertemplate','').startswith('department=') or 'department=' in t.get('hovertemplate','') for t in data):
                page=re.sub(r'<article class="panel chart">(?:(?!</article>).)*?<div id="'+re.escape(id)+r'"></div></article>','',page,flags=re.S)
            elif f'id="{id}"' in page[:page.index('const charts=')]: keep.append(item)
        page=re.sub(r'const charts=.*?;function palette',lambda _: 'const charts='+json.dumps(keep,ensure_ascii=True).replace('<','\\u003c')+';function palette',page,count=1,flags=re.S)
    if 'id="matrix-data"' in page: raise ValueError('Не удалось удалить персональную матрицу')
    page=re.sub(r'<button data-depth="\d+">(.*?)</button>',r'<span>\1</span>',page)
    page=re.sub(r' data-status="[^"]*"','',page)
    page=re.sub(r'<div class="between"><span>ORG_ID</span><b>.*?</b></div>','',page)
    return page.replace('Adoption Overview','Adoption Overview · агрегированный отчёт')
