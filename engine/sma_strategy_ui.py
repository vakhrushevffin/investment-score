import json

from engine.research_freshness import session_state

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from engine.historical_ui import render_history
from engine.drawdown_ui import render_drawdown, render_equity
from engine.sma_strategy import MODELS, VERSION, model_run, prepare, statistics
from scripts.update_sma_ledger import current_records, digest, records


@st.cache_data(show_spinner=False)
def build(history, ticker, bps):
    q = prepare(history, ticker)
    return q, {name:model_run(q,ticker,name,bps) for name in MODELS}


def render(history, ticker, source, ledger_path, *, published):
    st.header('SMA Strategy Monitor')
    st.caption('Историческая симуляция · $100 000 на модель · BUY/SELL обозначают модельные события')
    cost = st.number_input('Издержки за операцию, б.п.', min_value=0, max_value=100, value=0)
    try:
        clock = pd.Timestamp.now(tz="UTC")
        cutoff, _, _ = session_state(None, clock)
        available = history.loc[pd.to_datetime(history.date, errors="raise") <= cutoff]
        q, result = build(available, ticker, cost)
        checkpoint = current_records(ledger_path, ticker).get(ticker) if published and cost == 0 else None
    except (ValueError, OSError, KeyError) as error:
        st.warning(f'SMA Strategy Monitor: {error}')
        return
    checkpoint = checkpoint if checkpoint and checkpoint['hash']==digest(q) and checkpoint['methodology']==VERSION else None
    registered = checkpoint['timestamp'] if checkpoint else 'не подтверждено журналом'
    st.caption(f'{source} · {q.index[0]:%Y-%m-%d} – {q.index[-1]:%Y-%m-%d} · {len(q)} сессий · v{VERSION} · Обновление журнала: {registered}')
    if not checkpoint:
        st.info('Просмотр пересчёта. Метки регистрации и новых событий доступны для опубликованного архива с совпадающим журналом при 0 б.п.')
    expected, missing, freshness = session_state(q.index[-1], clock)
    metadata = ledger_path.with_name("research_update.json")
    report = {}
    if published and metadata.exists():
        try:
            report = json.loads(metadata.read_text())
        except (OSError, ValueError):
            report = {"result": "ERROR", "error": "Некорректный отчёт загрузки"}
    status = ("ERROR" if report.get("result") == "ERROR" else
              freshness if published else "UNVERIFIED")
    st.write({"Статус": status, "Дата QQQ": str(q.index[-1].date()),
              "Ожидаемая дата": str(expected.date()), "Пропущено сессий": len(missing),
              "Последняя успешная загрузка": report.get("success_utc"),
              "Причина ошибки": report.get("error")})
    if q.open.isna().any():
        st.warning('Часть цен Open отсутствует. Операции на таких открытиях не моделируются.')
    st.subheader('Model Overview' if status == 'CURRENT' else 'Исторический срез модели')
    for col, name in zip(st.columns(2), ('SMA50','SMA200')):
        curve, events, sma = result[name]
        mark = curve.iloc[-1]
        level = sma.iloc[-1]
        last = events[-1] if events else {}
        col.metric(name, f'${mark.equity:,.2f}')
        col.write({'close':round(mark.close,4), 'SMA':round(level,4), 'distance_pct':round(100*(mark.close/level-1),2),
                   'state':'LONG' if mark.shares else 'CASH', 'event':last.get('side'), 'date':last.get('event_date'),
                   'status':last.get('status'), 'unrealized_usd':round(mark.unrealized,2)})
    period = st.selectbox('Период графиков',('1Y','3Y','5Y','10Y','MAX'),index=1)
    start = q.index[0] if period=='MAX' else q.index[-1]-pd.DateOffset(years=int(period[:-1]))
    st.caption('Период меняет отображение графиков. Статистика рассчитана на всей доступной истории после прогрева.')
    st.subheader('Price & SMA Chart')
    chart = go.Figure()
    chart.add_scatter(x=q.loc[start:].index, y=q.loc[start:,'close'], name='Close')
    for name in ('SMA50','SMA200'):
        curve, events, sma = result[name]
        sma = sma.loc[start:]
        chart.add_scatter(x=sma.index,y=sma,name=name)
        if st.checkbox(f'Маркеры {name}', value=True):
            rows = [e for e in events if e['event_kind']=='CROSS' and pd.Timestamp(e['event_date'])>=start]
            chart.add_scatter(x=[e['event_date'] for e in rows],y=[e['event_close'] for e in rows],
                              mode='markers',name=f'{name} · событие',
                              text=[f"{e['side']} | модельное исполнение: {e.get('execution_date','—')} | {e['status']}" for e in rows],
                              hovertemplate='%{x}<br>%{text}<extra></extra>')
    st.plotly_chart(chart)
    st.subheader('Equity Curve')
    frames = render_equity(result, start)
    render_drawdown(frames, q.close, ticker)
    st.subheader('Performance Statistics')
    st.caption('Max Drawdown в этой таблице сохраняет конвенцию v2.6.0 с начальной отметкой капитала.')
    st.dataframe(pd.DataFrame({name:statistics(*r[:2]) for name,r in result.items()}).T)
    table = pd.DataFrame([e for r in result.values() for e in r[1]]).sort_values('event_date',ascending=False)
    table['new'] = table.id.isin(checkpoint['new'] if checkpoint else [])
    table['registered_at'] = table.id.map(checkpoint.get('registered', {}) if checkpoint else {})
    render_history(q, result, ticker, cost, history)
    st.subheader('Recent Trades')
    st.dataframe(table.reindex(columns=['ticker','model','event_date','side','execution_date','execution_price','status','new']).head(15),hide_index=True)
    st.subheader('Trade History')
    models = st.multiselect('Модель', list(MODELS), default=list(MODELS))
    statuses = sorted(table.status.unique())
    selected = st.multiselect('Статус', statuses, default=statuses)
    window = st.date_input('Даты событий', (pd.Timestamp(table.event_date.dropna().min()).date() if table.event_date.notna().any() else q.index[0].date(),q.index[-1].date()))
    shown = table[table.model.isin(models) & table.status.isin(selected)]
    if len(window)==2:
        shown = shown[shown.event_date.between(*(d.isoformat() for d in window))]
    st.dataframe(shown,hide_index=True)
    if checkpoint:
        with st.expander('Корректировки опубликованной истории'):
            revisions = [r for r in records(ledger_path) if r['ticker']==ticker and r['kind']=='REVISION']
            st.dataframe([{'UTC':r['timestamp'],'Through':r['through'],
                           'Changed':len(r['changes']),'Retired':len(r['retired'])}
                          for r in revisions],hide_index=True)
            if revisions:
                history = [r for r in records(ledger_path) if r['ticker']==ticker]
                st.download_button('Скачать версии журнала', '\n'.join(map(json.dumps, history)),
                                   file_name=f'{ticker}_sma_revisions.jsonl')
    st.download_button('Скачать журнал SMA CSV',shown.to_csv(index=False).encode('utf-8-sig'),file_name=f'{ticker}_sma.csv')
