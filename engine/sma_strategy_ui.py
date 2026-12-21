import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from engine.sma_strategy import MODELS, VERSION, model_run, prepare
from scripts.update_sma_ledger import current_records, digest, records


@st.cache_data(show_spinner=False)
def build(history, ticker, bps):
    q = prepare(history, ticker)
    return q, {name:model_run(q,ticker,name,bps) for name in MODELS}


def render_legacy_details(history, ticker, ledger_path, *, start, end, bps):
    """Show original contract-specific events and publication evidence."""
    try:
        available = history.loc[pd.to_datetime(history.date, errors="raise") <= pd.Timestamp(end)]
        q, result = build(available, ticker, bps)
        checkpoint = current_records(ledger_path, ticker).get(ticker) if bps == 0 else None
    except (ValueError, OSError, KeyError) as error:
        st.warning(f'Архив событий SMA: {error}')
        return
    checkpoint = checkpoint if checkpoint and checkpoint['hash']==digest(q) and checkpoint['methodology']==VERSION else None
    st.caption('Архив исходных сигналов SMA и статусов регистрации. Границы фильтруют события существовавшего legacy-журнала.')
    st.subheader('Price & SMA Chart')
    chart = go.Figure()
    chart.add_scatter(x=q.loc[start:].index, y=q.loc[start:,'close'], name='Close', line_color=STRATEGY_COLORS['M0'])
    for name in ('SMA50','SMA200'):
        curve, events, sma = result[name]
        sma = sma.loc[start:]
        chart.add_scatter(x=sma.index,y=sma,name=name,line_color=STRATEGY_COLORS['M1' if name=='SMA50' else 'M2'])
        if st.checkbox(f'Маркеры {name}', value=True):
            rows = [e for e in events if e['event_kind']=='CROSS' and start <= e['event_date'] <= end]
            chart.add_scatter(x=[e['event_date'] for e in rows],y=[e['event_close'] for e in rows],
                              mode='markers',marker_color=STRATEGY_COLORS['M1' if name=='SMA50' else 'M2'],name=f'{name} · событие',
                              text=[f"{e['side']} | модельное исполнение: {e.get('execution_date','—')} | {e['status']}" for e in rows],
                              hovertemplate='%{x}<br>%{text}<extra></extra>')
    display_chart(chart, "QQQ, USD")
    table = pd.DataFrame([e for r in result.values() for e in r[1]]).sort_values('event_date',ascending=False)
    table['new'] = table.id.isin(checkpoint['new'] if checkpoint else [])
    table['registered_at'] = table.id.map(checkpoint.get('registered', {}) if checkpoint else {})
    st.subheader('Архив событий legacy SMA')
    table = table.loc[table.event_date.between(start, end)]
    models = st.multiselect('Модель', list(MODELS), default=list(MODELS))
    statuses = sorted(table.status.unique())
    selected = st.multiselect('Статус', statuses, default=statuses)
    window = st.date_input('Даты событий', (pd.Timestamp(start).date(), pd.Timestamp(end).date()), min_value=pd.Timestamp(start).date(), max_value=pd.Timestamp(end).date())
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


STRATEGY_COLORS = {
    "M0": "#000000", "M1": "#165DCC", "M2": "#D1242F",
    "M3": "#884724", "M4": "#148043",
}


def display_chart(fig, axis):
    fig.update_layout(
        showlegend=True, yaxis_title=axis, height=465,
        legend=dict(x=1.02, xanchor="left", y=1, yanchor="top",
                    orientation="v", traceorder="normal", font=dict(size=11)),
        margin=dict(l=10, r=10, t=15, b=15),
        paper_bgcolor="white", plot_bgcolor="white", font_color="#18202A",
        template="plotly_white", hovermode="closest",
    )
    st.plotly_chart(fig, theme=None, use_container_width=True)


def trades_chart(close, operations, model, label):
    fig = go.Figure()
    fig.add_scatter(x=close.index, y=close, name="QQQ · закрытие", mode="lines",
                    line=dict(color=STRATEGY_COLORS[model], width=1.6))
    for side, title, symbol, color in [
        ("BUY", "Покупка", "triangle-up", "#09833F"),
        ("SELL", "Продажа", "triangle-down", "#D1242F"),
    ]:
        fills = operations.loc[operations["Side"] == side]
        if fills.empty:
            continue
        fig.add_scatter(
            x=fills["Date"], y=fills["Open"], name=title, mode="markers",
            marker=dict(symbol=symbol, size=11, color=color, line=dict(color="white", width=0.8)),
            customdata=fills[["Shares_Change", "Nominal", "Fee"]].to_numpy(),
            hovertemplate=label + " · " + title + "<br>%{x|%d.%m.%Y} · $%{y:.2f}"
                          "<br>Изменение позиции: %{customdata[0]:+.4f}"
                          "<br>Объём: $%{customdata[1]:,.2f}"
                          "<br>Издержки: $%{customdata[2]:,.2f}<extra></extra>",
        )
    return fig
