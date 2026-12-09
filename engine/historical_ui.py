import pandas as pd
import streamlit as st

from engine.drawdown import history
from engine.historical_analytics import cycles, high_low
from engine.sma_strategy import MODELS, model_run, statistics


def render_history(q,result,ticker,cost,bars):
    st.subheader('Historical Coverage')
    first,last=q.index[[0,-1]]
    st.write(dict(start=first.date(),end=last.date(),coverage='UNVERIFIED',sessions=len(q),
                  sma50=q.index[49].date(),sma200=q.index[199].date(),
                  backtest_start=q.index[200].date(),backtest_end=last.date()))
    period=st.selectbox('Период статистики',('1Y','3Y','5Y','10Y','20Y','MAX','Custom Date Range'),index=5)
    start,end=q.index[200],last
    if period.endswith('Y'):
        start=last-pd.DateOffset(years=int(period[:-1]))
    if period=='Custom Date Range':
        dates=st.date_input('Даты анализа',(start.date(),last.date()),min_value=first.date(),max_value=last.date())
        if len(dates)!=2:
            return
        start,end=map(pd.Timestamp,dates)
    index=max(200,int(q.index.searchsorted(start)))
    if index>=len(q) or q.index[index]>end:
        st.info('После прогрева в окне нет данных.')
        return
    start=q.index[index]
    st.caption(f'Фактическое начало: {start:%F}.')
    recalc=st.radio('Режим',('Участок существующего капитала','Новый расчёт с $100 000')).startswith('Новый')
    stats={}
    for name in MODELS:
        if recalc:
            curve,events,_=model_run(q.loc[:end],ticker,name,cost,start_index=index)
            initial=100000
        else:
            full,events,_=result[name]
            curve=full.loc[start:end]
            previous=full.loc[full.index<start,'equity']
            initial=float(previous.iloc[-1]) if len(previous) else 100000
            events=[e for e in events if e.get('entry_date','')>=str(start.date())
                    and e.get('exit_date','9999')<=str(end.date())]
        row=statistics(curve,events,initial)
        dd=history(curve.equity if recalc else full.equity).current_drawdown.loc[start:end]
        row.update(max_drawdown=dd.min(),current_drawdown=dd.iloc[-1],
                   calmar=row['cagr']/abs(dd.min()) if dd.min()<0 and row['cagr'] is not None else None)
        stats[name]=row
    st.dataframe(pd.DataFrame(stats).T)
    full,_,_=model_run(q,ticker,'Buy & Hold',cost,start_index=0)
    st.write('Buy & Hold · весь архив, итог USD',float(full.equity.iloc[-1]))
    st.subheader('Historical Drawdown Table')
    selected=st.selectbox('Ряд эпизодов',(*MODELS,'Instrument Close'))
    values=q.close if selected=='Instrument Close' else result[selected][0].equity
    st.dataframe(cycles(values).sort_values('drawdown').head(30),hide_index=True)
    if {'high','low'} <= set(bars):
        market=bars.loc[bars.ticker.eq(ticker)].set_index('date')
        market.index=pd.to_datetime(market.index)
        market=market.reindex(q.index)
        try:
            decline=high_low(pd.to_numeric(market.high),pd.to_numeric(market.low))
            st.caption(f'High → Low разных сессий: {decline.min():.2%}. Внутридневной порядок неизвестен.')
        except ValueError as error:
            st.warning(str(error))
