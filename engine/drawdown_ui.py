"""Drawdown charts and tables for the research monitor."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from engine.drawdown import history, summary

COLORS = ('#3478bf', '#ad6339', '#258975')
ROWS = (
    ('value','Current Equity','usd'), ('hwm','High Water Mark','usd'),
    ('hwm_date','HWM Date','date'), ('current_drawdown','Current Drawdown','pct'),
    ('current_drawdown_usd','Current Drawdown USD','usd'),
    ('max_drawdown','Max Drawdown','pct'), ('max_drawdown_1y','Max Drawdown 1Y','pct'),
    ('max_drawdown_3y','Max Drawdown 3Y','pct'), ('max_drawdown_5y','Max Drawdown 5Y','pct'),
    ('underwater_sessions','Days Underwater','days'), ('recovery_required','Recovery Required','pct'),
)


def format_value(data, key, style):
    value = data[key]
    if pd.isna(value):
        return '—'
    if style == 'days':
        return f"{int(value)} сесс. / {data['underwater_days']} кал. дн."
    if style == 'date':
        return value.strftime('%Y-%m-%d')
    return f'{value:.2%}' if style == 'pct' else f'{value:,.2f}'


def render_equity(result, start):
    frames = {}
    show_hwm = st.checkbox('Показать High Water Mark на графике капитала')
    chart = go.Figure()
    for (model, (curve, _, _)), color in zip(result.items(), COLORS):
        values = curve.equity
        try:
            frames[model] = history(values)
        except ValueError as error:
            st.warning(f'{model}: {error}')
        view = values.loc[start:]
        chart.add_scatter(x=view.index, y=view, name=model, line_color=color)
        if show_hwm and model in frames:
            peaks = frames[model].hwm.loc[start:]
            chart.add_scatter(x=peaks.index,y=peaks,name=f'{model} HWM',
                              line=dict(color=color,dash='dot'))
    chart.update_layout(yaxis_title='USD')
    st.plotly_chart(chart, key='sma_equity')
    return frames


def render_drawdown(frames, close, ticker):
    st.subheader('Drawdown Analytics')
    st.markdown('**Drawdown Summary**')
    rows = [label for _,label,_ in ROWS]
    table = pd.DataFrame({
        model: [format_value(summary_data, key, style) for key,_,style in ROWS]
        for model, summary_data in ((name,summary(frame)) for name,frame in frames.items())
    }, index=rows)
    if frames:
        st.dataframe(table)
    st.caption('Текущая просадка и графики опираются на максимум всей доступной истории. '
               'В 1Y, 3Y и 5Y максимум отсчитывается внутри окна. «—» означает недостаточную историю.')
    st.markdown('**Drawdown Chart**')
    period = st.selectbox('Период графика просадки', ('1Y','3Y','5Y','10Y','MAX'), index=1)
    chart = go.Figure()
    for column, (name, frame) in zip(st.columns(3),frames.items()):
        if not column.checkbox(name, value=True, key=f'dd_toggle_{name}'):
            continue
        start = frame.index[0] if period == 'MAX' else frame.index[-1]-pd.DateOffset(years=int(period[:-1]))
        view = frame.current_drawdown.loc[start:]
        chart.add_scatter(x=view.index,y=view,name=name, line_color=COLORS[list(table.columns).index(name)],
                          hovertemplate='%{x|%Y-%m-%d}<br>%{y:.2%}')
    chart.add_hline(y=0,line_color='#82929e')
    chart.update_yaxes(tickformat='.0%', rangemode='tozero', title='Просадка')
    st.plotly_chart(chart, key='sma_drawdown')
    st.markdown(f'**Instrument Price Drawdown · {ticker}**')
    st.caption('Закрытие с поправкой на сплиты. Дивиденды в ценовой ряд не включены.')
    try:
        data = summary(history(close))
    except ValueError as error:
        st.warning(str(error))
        return
    price_rows = [(key, {'value':'Последнее закрытие','hwm':'Максимум цены','hwm_date':'Дата максимума'}.get(key,label), style)
                  for key,label,style in ROWS if key != 'current_drawdown_usd']
    st.dataframe(pd.DataFrame({'Показатель':[label for _,label,_ in price_rows],
                              'Значение':[format_value(data,key,style) for key,_,style in price_rows]}),
                 hide_index=True)
