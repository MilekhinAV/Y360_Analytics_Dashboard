"""Presentation only: restyle the existing self-contained Plotly report."""
import json, re, html, base64, struct
from pathlib import Path

COLORS={'Активен':'#219653','Нет активности':'#d95359','Недостаточно данных':'#e5a331','Отключён':'#969ca5'}
NAMES={'active':'Активен','no_activity':'Нет активности','inactive':'Нет активности','unknown':'Недостаточно данных','mail_sent_letters_count':'Отправлено','mail_read_letters_count':'Прочитано','mail_replied_letters_count':'Ответы','mail_received_letters_count':'Получено','disk_uploaded_files_count':'Загружено','disk_file_views_count':'Просмотры','disk_downloaded_files_count':'Скачано','telemost_calls_count':'Звонки','telemost_conferences_count':'Участие в ВКС','telemost_conferences_created_count':'Создано ВКС','telemost_live_streams_created_count':'Создано трансляций','telemost_live_streams_count':'Трансляции','telemost_chats_created_count':'Создано чатов','telemost_channels_created_count':'Создано каналов','telemost_conferences_total_time_minutes':'Минуты участия','observed':'Наблюдаемые аккаунты','domain':'Корпоративные','portal':'Портальные'}
def array(v):
    if isinstance(v,list): return v
    if isinstance(v,dict) and 'bdata' in v:
        return [x[0] for x in struct.iter_unpack('<'+{'i1':'b','i2':'h','i4':'i','u1':'B','u2':'H','u4':'I','f4':'f','f8':'d'}[v['dtype']],base64.b64decode(v['bdata']))]
    raise ValueError('Неизвестный формат массива')
def enc(v): return json.dumps(v,ensure_ascii=True,separators=(',',':')).replace('<','\\u003c')
def redesign(page, user_rows=None):
    from matrix_ui import matrix_panel, CSS, JS
    if 'id="y360-v2"' in page: raise ValueError('Используйте исходный HTML v1 или повторно сформируйте отчёт из JSON')
    decoder=json.JSONDecoder(); plots=[]
    for m in re.finditer(r'Plotly.newPlot\(\s*"([^"]+)"\s*,\s*',page):
        data,n=decoder.raw_decode(page[m.end():]); tail=page[m.end()+n:].lstrip(); layout,k=decoder.raw_decode(tail[1:].lstrip()); plots.append((m.group(1),data,layout))
    if len(plots)<2: raise ValueError('Графики не найдены')
    pie=plots[0][1][0]; counts=dict(zip(pie['labels'],array(pie['values']))); total=sum(counts.values()); esc=html.escape
    enabled_total=sum(array(t['y'])[0] for t in plots[1][1]) if plots[1][1] else 0
    cards=''.join(f'<article class="metric" data-status="{esc(k)}"><small>{esc(k)}</small><b style="color:{c}">{counts.get(k,0):,}</b><small>{counts.get(k,0)/max(total,1):.1%} от наблюдаемых</small></article>' for k,c in COLORS.items())
    traces=plots[1][1]; services=traces[0]['x']; vals={t['name']:array(t['y']) for t in traces}; bars=''
    for i,name in sorted(enumerate(services),key=lambda p:-vals['active'][p[0]]):
        nums=[vals[k][i] for k in ('active','no_activity','unknown')]; den=sum(nums); segments=''.join(f'<span title="{esc(label)}: {v}" style="width:{100*v/max(den,1)}%;background:{COLORS[label]}">{v if v else ""}</span>' for label,v in zip(list(COLORS)[:3],nums) if v)
        bars+=f'<div class="service"><div class="between"><span>{esc(name)}</span><b>{nums[0]} из {den} · {nums[0]/max(den,1):.1%}</b></div><div class="stack">{segments}</div></div>'
    legend=''.join(f'<div class="between"><span><i style="background:{c}"></i>{esc(k)}</span><b>{counts.get(k,0)}</b></div>' for k,c in COLORS.items())
    offset=0; stops=[]
    for k,c in COLORS.items():
        end=offset+100*counts.get(k,0)/max(total,1);stops.append(f'{c} {offset}% {end}%');offset=end
    overview=f'<div class="metrics"><article class="metric"><small>Всего аккаунтов</small><b>{total:,}</b><small>В полученной выборке</small></article>{cards}</div><div class="overview"><article class="panel"><h2>Активность аккаунтов</h2><div class="donutrow"><div class="donut" style="background:conic-gradient({",".join(stops)})"><div><b>{total}</b><small>Аккаунтов</small></div></div><div class="legend">{legend}</div></div></article><article class="panel"><h2>Востребованность сервисов</h2><p class="muted">Включённые наблюдаемые аккаунты</p>{bars}<div class="keys">'+''.join(f'<span><i style="background:{c}"></i>{esc(k)}</span>' for k,c in list(COLORS.items())[:3])+'</div></article></div>'
    # Keep every original Plotly trace and its data, including typed arrays.
    groups={}; configs=[]
    for idx,(id,data,layout) in enumerate(plots):
        title=layout.get('title',{}).get('text','График'); group=('Обзор' if idx<2 else 'Динамика' if any(w in title for w in ('Ежедневная','Календарь','WAU','Покрытие')) else 'Сервисы' if title.startswith(('Почта','Диск','Телемост')) else 'Пользователи')
        if idx in (0,1): continue  # Already represented by native HTML overview.
        if 'Матрица активности' in title:
            if user_rows is None:
                trace=data[0]; z=trace['z']; flat=array(z) if isinstance(z,dict) else None
                if flat is not None: z=[flat[i:i+len(trace['x'])] for i in range(0,len(flat),len(trace['x']))]
                user_rows=[dict(uid=str(uid).removeprefix('UID '),login='',name='',department='',status='Активен' if 1 in v else 'Недостаточно данных' if -1 in v else 'Нет активности',values=v) for uid,v in zip(trace['y'],z)]
                partial=True
            else: partial=False
            groups.setdefault('Пользователи',[]).append(matrix_panel(user_rows,data[0]['x'],partial));continue
        if 'Глубина использования' in title or 'Количество используемых групп' in title:
            values=array(data[0]['x']); n=len(values); nums=[values.count(i) for i in range(5)]
            lines=''.join(f'<div class="service"><div class="between"><button data-depth="{i}">{i} — {label}</button><b>{v}</b></div><div class="stack"><span style="width:{100*v/max(n,1)}%;background:#6394e8">{v if v else ""}</span></div></div>' for i,(label,v) in enumerate(zip(['Нет подтверждённого использования','Одна группа','Две группы','Три группы','Все четыре группы'],nums)))
            groups.setdefault('Пользователи',[]).append(f'<article class="panel"><h2>Вовлечённость пользователей</h2><p>Сколько групп операций использовал каждый включённый аккаунт за период.</p>{lines}<p>Среднее: {sum(values)/max(n,1):.2f} · 2 и более: {sum(nums[2:])} из {n}</p><small>Ноль не означает неактивность: возможны пропуски. Создание чатов/каналов — отдельная группа операций, не вся активность Мессенджера.</small></article>');continue
        for t in data:
            if title.startswith('Типы аккаунтов') and isinstance(t.get('x'),list): t['x']=[NAMES.get(x,x) for x in t['x']]
            name=t.get('name',''); translated=NAMES.get(name,name);t['name']=translated
            if translated in COLORS and t['type']!='pie': t.setdefault('marker',{})['color']=COLORS[translated]
            if 'hovertemplate' in t:
                for a,b in sorted({**NAMES,'status':'Статус','account_type':'Тип аккаунта','count':'Количество','department':'Подразделение','variable':'Показатель','value':'Значение','date':'Дата'}.items(),key=lambda x:-len(x[0])): t['hovertemplate']=re.sub(r'(?<![\w])'+re.escape(a)+r'(?![\w])',lambda _:b,t['hovertemplate'])
            if t['type']=='pie': t['marker']={'colors':[COLORS.get(k,'#969ca5') for k in t['labels']]};t['hole']=.72
        if idx==1:
            for t in data: t['x'],t['y']=t['y'],t['x']; t['orientation']='h';t['hovertemplate']='%{y}: %{x}<extra>%{fullData.name}</extra>';t['texttemplate']='%{x}';t['textposition']='inside'
            layout['xaxis']={'title':{'text':'Пользователи'}};layout['yaxis']={'autorange':'reversed','automargin':True}
        layout.pop('template',None);layout.pop('width',None);layout['title']={'text':''};layout['autosize']=True;layout['height']=max(420,layout.get('height',350));layout['margin']={'l':75,'r':35,'t':25,'b':130};layout['legend']={'orientation':'h','y':-0.24,'x':0,'yanchor':'top'};
        for k in ('xaxis','yaxis'):
            if k in layout:
                layout[k]['automargin']=True
                if isinstance(layout[k].get('title'),dict):
                    label=layout[k]['title'].get('text','');layout[k]['title']['text']=NAMES.get(label,{'variable':'Показатель','value':'Количество','date':'Дата','observed':'Аккаунты','count':'Количество','account_type':'Тип аккаунта'}.get(label,label))
        if 'xaxis' in layout:
            layout['xaxis']['title']={'text':''}
            if any(t.get('x') and isinstance(t['x'],list) and isinstance(t['x'][0],str) and re.match(r'^\d{4}-\d{2}-\d{2}',t['x'][0]) for t in data): layout['xaxis']['tickformat']='%d.%m.%Y'
        control=''
        if title.startswith('Пересечение аудиторий'):
            control=f'<div class="filters"><button data-cross="{id}" data-mode="count">Количество</button><button data-cross="{id}" data-mode="pct">Проценты</button></div><p class="chart-note">Процент от подтверждённой аудитории сервиса в строке.</p>'
            data[0]['texttemplate']='%{z}'
        if title.startswith('Ежедневная'):
            control=f'<div class="filters"><button data-trend="{id}" data-mode="daily">По дням</button><button data-trend="{id}" data-mode="avg">Среднее за 7 дней</button></div><p class="chart-note">Среднее по 7 календарным дням; пропуски не заменяются нулями.</p>'
        groups.setdefault(group,[]).append(f'<article class="panel chart"><h2>{esc(title)}</h2>{control}<div id="{esc(id)}"></div></article>');configs.append([id,data,layout])
    head=re.search(r'<main>(.*?)<div class="cards">',page,re.S); header=head.group(1) if head else '<h1>Яндекс 360</h1>'
    header=header.replace('<h1>','<h1>').replace('аналитика использования','Adoption Overview')
    note=re.search(r'</div><p>(Полученные письма.*?)</p>',page,re.S);note=note.group(1) if note else ''
    library=page[page.index('<script>'):page.index('</script>')+9]
    css='''*{box-sizing:border-box} :root{color-scheme:dark;--bg:#18191c;--panel:#292b2e;--text:#f2f3f5;--muted:#aeb2ba;--border:#404247;--grid:#404247} :root.light{color-scheme:light;--bg:#eef1f5;--panel:#fff;--text:#202632;--muted:#586273;--border:#dce1e8;--grid:#e6e9ef}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,sans-serif}main{max-width:1450px;margin:auto;padding:28px}h1{font-size:29px;margin:0}h2{font-size:17px;margin:0 0 16px}p,small,.muted{color:var(--muted)}small{display:block}.toolbar,.between{display:flex;align-items:center;justify-content:space-between;gap:12px}.toolbar{margin-bottom:20px}button,a{color:var(--text);background:var(--panel);border:1px solid var(--border);border-radius:8px;padding:9px 14px;text-decoration:none;font:inherit;cursor:pointer}nav{display:flex;gap:8px;flex-wrap:wrap;margin:20px 0}.metrics{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px}.metric,.panel{background:var(--panel);border:1px solid var(--border);border-radius:14px;padding:20px;min-width:0}.metric b{font-size:34px;display:block;font-variant-numeric:tabular-nums}.overview{display:grid;grid-template-columns:1fr 1.25fr;gap:16px;margin:16px 0}.donutrow{display:flex;gap:24px;align-items:center;min-height:250px}.donut{width:160px;aspect-ratio:1;border-radius:50%;display:grid;place-items:center;flex-shrink:0}.donut>div{width:72%;aspect-ratio:1;background:var(--panel);border-radius:50%;display:grid;align-content:center;text-align:center}.donut b{font-size:32px}.legend{flex:1;display:grid;gap:14px}.keys{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-top:16px}i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:8px}.service{margin:14px 0}.stack{display:flex;border-radius:7px;overflow:hidden;height:26px;margin-top:6px}.stack span{display:grid;place-items:center;color:#fff;font-size:12px;overflow:hidden;white-space:nowrap}.warning{border-left:3px solid #e5a331;padding:10px 14px;background:var(--panel);border-radius:6px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.chart:has(.js-plotly-plot){overflow:hidden}.chart h2{margin-bottom:0}.group{margin-top:30px;scroll-margin-top:15px}.group>h2{font-size:22px}.chart:has([id]){min-width:0}@media(max-width:1000px){.metrics{grid-template-columns:repeat(3,1fr)}.overview,.grid{grid-template-columns:1fr}}@media(max-width:540px){main{padding:12px}.metrics{grid-template-columns:repeat(2,1fr)}.donutrow{flex-direction:column;align-items:stretch}.donut{align-self:center}.metric{padding:12px}.metric b{font-size:27px}.toolbar{align-items:flex-start}}'''
    css+=CSS
    nav=''.join(f'<a href="#g{i}">{esc(g)}</a>' for i,g in enumerate(groups))
    sections=''.join(f'<section class="group" id="g{i}"><h2>{esc(g)} · подробности</h2><div class="grid">{"".join(items)}</div></section>' for i,(g,items) in enumerate(groups.items()))
    js='''const charts=DATA;function palette(){let s=getComputedStyle(document.documentElement);return {paper_bgcolor:s.getPropertyValue('--panel').trim(),plot_bgcolor:s.getPropertyValue('--panel').trim(),font:{color:s.getPropertyValue('--text').trim(),size:13,family:'system-ui, sans-serif'},'xaxis.gridcolor':s.getPropertyValue('--grid').trim(),'yaxis.gridcolor':s.getPropertyValue('--grid').trim()}};const ready=Promise.all(charts.map(([id,data,layout])=>Plotly.newPlot(id,data,{...layout,paper_bgcolor:palette().paper_bgcolor,plot_bgcolor:palette().plot_bgcolor,font:palette().font},{responsive:true,displaylogo:false})));document.getElementById('theme').onclick=async()=>{document.documentElement.classList.toggle('light');await ready;charts.forEach(([id])=>Plotly.relayout(id,palette()))};ready.then(()=>charts.forEach(([id])=>Plotly.relayout(id,palette())));'''.replace('DATA',enc(configs),1)
    js+=JS+r""";ready.then(()=>{for(const b of document.querySelectorAll('[data-trend]'))b.onclick=()=>{const id=b.dataset.trend,original=charts.find(c=>c[0]===id)[1];const next=original.map(t=>{if(b.dataset.mode==='daily')return {...t};let y=t.y;if(!Array.isArray(y)){const raw=atob(y.bdata),bytes=Uint8Array.from(raw,c=>c.charCodeAt(0)),types={i1:Int8Array,i2:Int16Array,i4:Int32Array,u1:Uint8Array,u2:Uint16Array,u4:Uint32Array,f4:Float32Array,f8:Float64Array};y=Array.from(new types[y.dtype](bytes.buffer))}return {...t,y:y.map((v,i)=>{const a=y.slice(i-6,i+1);return i>=6&&a.every(x=>typeof x==='number'&&Number.isFinite(x))?a.reduce((s,x)=>s+x,0)/7:null})}});Plotly.restyle(id,{y:next.map(t=>t.y)})}});"""
    js+=r""";ready.then(()=>{for(const b of document.querySelectorAll('[data-cross]'))b.onclick=()=>{const id=b.dataset.cross,t=charts.find(c=>c[0]===id)[1][0];let z=t.z;if(!Array.isArray(z)){const bytes=Uint8Array.from(atob(z.bdata),c=>c.charCodeAt(0)),types={i1:Int8Array,i2:Int16Array,i4:Int32Array,u1:Uint8Array,u2:Uint16Array,u4:Uint32Array,f4:Float32Array,f8:Float64Array};const a=Array.from(new types[z.dtype](bytes.buffer));z=Array.from({length:t.y.length},(_,i)=>a.slice(i*t.x.length,(i+1)*t.x.length))}const pct=b.dataset.mode==='pct';const v=pct?z.map((r,i)=>r.map(x=>r[i]?Math.round(100*x/r[i]):null)):z;Plotly.restyle(id,{z:[v],texttemplate:pct?'%{z}%':'%{z}',zauto:true})}});"""
    return f'<!doctype html><html lang="ru" id="y360-v21"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Y360 Analytics v2.1</title><style>{css}</style>{library}</head><body><main><div class="toolbar"><span class="muted">Y360 ANALYTICS / 2.1</span><button id="theme">Светлая / тёмная тема</button></div>{header}{overview}<nav>{nav}</nav>{sections}<p>{note}</p><p>Источник: API Яндекс 360 / локальные JSON и CSV. Графики отражают наблюдаемые данные.</p></main><script>{js}</script></body></html>'

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('output',type=Path);a=p.parse_args();a.output.write_text(redesign(a.source.read_text(encoding='utf-8')),encoding='utf-8')
