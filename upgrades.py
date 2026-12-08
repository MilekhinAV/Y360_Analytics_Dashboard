"""v2.3 analytical additions; aggregate and administrative sections separated."""
import json, html, re
import pandas as pd
import numpy as np
from insights import card, metric, pct, fmt
from dashboard_design import NAMES

def classify(active,known,days):
    if not days or known!=days: return 'Недостаточно данных'
    p=active/days
    return 'Без активности' if p==0 else 'Ежедневные (80–100%)' if p>=.8 else 'Регулярные (40–<80%)' if p>=.4 else 'Периодические (10–<40%)' if p>=.1 else 'Эпизодические (<10%)'

def comparison(result,previous):
    from analytics import analyze
    d,u,_,_,q,start,end=result
    if previous is None:
        h=q['days']//2
        if not h:return '<p>Недостаточно дней.</p>'
        a=end-pd.Timedelta(days=2*h-1); b=end-pd.Timedelta(days=h)
        try:
            previous=analyze(d,a,b,q['partial_source']); result=analyze(d,b+pd.Timedelta(days=1),end,q['partial_source'])
        except ValueError:return '<p>Недостаточно наблюдений в одном из интервалов.</p>'
    def cohort(r):
        u=r[1]; return u[u.is_enabled.eq(True)]
    a,b=cohort(previous),cohort(result); common=a.index.intersection(b.index)
    known=common[a.loc[common,'active'].notna() & b.loc[common,'active'].notna()]
    body=''
    for label,r,x in [('Ранее',previous,a),('Сейчас',result,b)]:
        body+=metric(label,f'{r[5]:%d.%m.%Y} — {r[6]:%d.%m.%Y}')+metric('Наблюдаемые / включённые',f'{len(r[1])} / {len(x)}')+metric('Активные',f'{int(x.active.sum())} из {len(x)} · {pct(x.active.sum(),len(x))}')+metric('Календарное покрытие',pct(r[4]['rows'],r[4]['users']*r[4]['days']))
    if len(a) and len(b):body+=metric('Изменение доли',f'{100*(b.active.sum()/len(b)-a.active.sum()/len(a)):+.1f} п.п.')
    body+=metric('Общие включённые UID',len(common))+metric('С известным статусом в обоих периодах',len(known))
    if len(known):
        x,y=a.loc[known,'active'].sum(),b.loc[known,'active'].sum();body+=metric('Активность сопоставимой группы',f'{pct(x,len(known))} → {pct(y,len(known))} · {100*(y-x)/len(known):+.1f} п.п.')
    if previous[4]['partial_source'] or result[4]['partial_source']:body+='<p>Внимание: источник неполный.</p>'
    return body+'<small>Статус включения — последняя запись каждого периода. Общая группа исключает неизвестные статусы; это наблюдаемое сравнение, не доказательство причин изменения.</small>'

def sections(result,previous=None,admin=True):
    d,u,daily,s,q,start,end=result; e=u[u.is_enabled.eq(True)]; n=len(e); weekdays=len(pd.bdate_range(start,end)); days=q['days']
    reg={mode:pd.Series([classify(r[ac],r[kn],den) for _,r in e.iterrows()],dtype=str).value_counts().to_dict() for mode,ac,kn,den in [('calendar','active_days','known_days',days),('weekday','active_workdays','known_workdays',weekdays)]}
    def regbody(mode):
        counts=reg[mode]; regular=sum(v for k,v in counts.items() if k.startswith(('Ежедневные','Регулярные')))
        return metric('Регулярное использование',f'{regular} из {n} · {pct(regular,n)}')+''.join(metric(k,v) for k,v in counts.items())
    regpanel=card('Регулярность использования','<div class="filters"><label>Календарь <select id="regmode"><option value="calendar">Все дни</option><option value="weekday">Пн–Пт</option></select></label></div><div id="reg-calendar">'+regbody('calendar')+'</div><div id="reg-weekday" hidden>'+regbody('weekday')+'</div><small>Пн–Пт без учёта праздников. Категории требуют полного покрытия выбранных дней.</small>')
    # Per-day enabled population, not end-of-period cohort.
    de=d[d.is_enabled.eq(True)]; den=de.groupby('date').size().reindex(daily.index); num=de.groupby('date').active.sum().reindex(daily.index); rate=(num/den*100).where(den.gt(0)); dates=[str(x.date()) for x in daily.index]
    def vals(series):return [None if pd.isna(x) else float(x) for x in series]
    data={'dates':dates,'count':vals(num),'den':vals(den),'pct':vals(rate)}
    trend=card('Активность включённых аккаунтов по дням','<div class="filters"><select id="relmode"><option value="pct">Доля, %</option><option value="count">Количество</option></select></div><div id="relchart"></div><small>Подтверждённая активность / все наблюдаемые включённые аккаунты соответствующего дня. Неизвестные статусы остаются в знаменателе; отсутствие наблюдений — разрыв.</small>')
    pareto={}
    for c in ['mail_sent_letters_count','disk_uploaded_files_count','telemost_conferences_total_time_minutes']:
        v=u[c].dropna(); v=v[v.gt(0)].sort_values(ascending=False); total=v.sum(); pareto[c]={'rank':list(range(1,len(v)+1)),'share':vals(v.cumsum()/total*100) if total else [],'n80':int((v.cumsum()<total*.8).sum()+1) if total else 0,'total':float(total)}
    pbody='<select id="paretomode">'+''.join(f'<option value="{c}">{html.escape(NAMES[c])}</option>' for c in pareto)+'</select><div id="paretochart"></div><p id="paretonote"></p><small>Ранжирование аккаунтов с ненулевыми наблюдаемыми операциями; без UID. Включает исторические аккаунты.</small>'
    passport=metric('Версия методики','2.4 (импорт 2.4.1)')+metric('Период',f'{start:%d.%m.%Y} — {end:%d.%m.%Y}')+metric('Источник',q.get('source','JSON / API'))+metric('Пагинация', 'CSV: завершённость выгрузки не подтверждена' if q.get('source')=='Локальный CSV' else 'Есть незавершённый курсор' if q['partial_source'] else 'Последний курсор отсутствует; полнота календаря отдельно')+metric('Фильтр',q.get('account','all'))+metric('Сформирован',pd.Timestamp.now(tz='UTC').strftime('%Y-%m-%d %H:%M UTC'))
    if admin: passport+=metric('ORG_ID',q.get('org_id') or 'Не задан')
    passport+='<small>Активность — наблюдаемые действия, не входы и не производительность. Подразделения относятся к текущему Directory.</small>'
    payload=json.dumps({'trend':data,'pareto':pareto},ensure_ascii=True,allow_nan=False).replace('<','\\u003c')
    return '<div class="grid">'+regpanel+trend+card('Концентрация операций · Парето',pbody)+card('Паспорт отчёта',passport)+'</div><script type="application/json" id="upgrade-data">'+payload+'</script>'

JS=r'''(()=>{const el=id=>document.getElementById(id);if(!el('upgrade-data'))return;const {trend,pareto}=JSON.parse(el('upgrade-data').textContent);el('regmode').onchange=()=>{for(const m of ['calendar','weekday'])el('reg-'+m).hidden=el('regmode').value!==m;window.dispatchEvent(new CustomEvent('regularity-mode',{detail:el('regmode').value}))};function trendPlot(){const m=el('relmode').value;Plotly.react('relchart',[{x:trend.dates,y:trend[m],customdata:trend.den,type:'scatter',mode:'lines',line:{color:'#219653'},hovertemplate:'%{x}: %{y:.1f}<br>Включённых: %{customdata}<extra></extra>'}],{...palette(),height:320,margin:{l:55,r:20,t:20,b:55},xaxis:{tickformat:'%d.%m.%Y'},yaxis:{rangemode:'tozero',ticksuffix:m==='pct'?'%':''}},{responsive:true,displaylogo:false})}function pPlot(){const p=pareto[el('paretomode').value];Plotly.react('paretochart',[{x:p.rank,y:p.share,type:'scatter',mode:'lines+markers',line:{color:'#219653'},hovertemplate:'Аккаунтов: %{x}<br>Накоплено: %{y:.1f}%<extra></extra>'}],{...palette(),height:320,margin:{l:55,r:20,t:20,b:55},xaxis:{title:'Число аккаунтов'},yaxis:{range:[0,105],ticksuffix:'%'},shapes:[{type:'line',xref:'paper',x0:0,x1:1,y0:80,y1:80,line:{dash:'dash',color:'#e5a331'}}]},{responsive:true,displaylogo:false});el('paretonote').textContent=p.n80?`${p.n80} из ${p.rank.length} аккаунтов обеспечивают не менее 80% операций`:'Нет ненулевых наблюдений'}el('relmode').onchange=trendPlot;el('paretomode').onchange=pPlot;el('theme').addEventListener('click',()=>{trendPlot();pPlot()});trendPlot();pPlot();if(el('matrix-data')){for(const b of document.querySelectorAll('[data-status],[data-depth]')){if(b.dataset.status==='Отключён')continue;b.style.cursor='pointer';b.onclick=()=>window.dispatchEvent(new CustomEvent('matrix-filter',{detail:b.dataset.depth!==undefined?{depth:+b.dataset.depth}:{status:b.dataset.status}}))}}const print=el('print-report');if(print)print.onclick=async()=>{const was=document.documentElement.classList.contains('light');document.documentElement.classList.add('light');await ready;await Promise.all(charts.map(([id])=>Plotly.relayout(id,palette())));trendPlot();pPlot();window.print();if(!was){document.documentElement.classList.remove('light');charts.forEach(([id])=>Plotly.relayout(id,palette()));trendPlot();pPlot()}}})();'''
