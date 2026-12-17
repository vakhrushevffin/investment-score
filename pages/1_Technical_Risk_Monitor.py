"""Technical Risk Monitor and the existing SMA Strategy Monitor."""
import io
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from engine.research_freshness import session_state
from engine.research_instruments import RESEARCH
from engine.sma_strategy_ui import render as render_sma_monitor
from engine.technical_risk import NAMES, archive_signals, read_bars
from scripts.update_data import registry

GREEN, RED, MISSING = "🟢", "🔴", "●"
EXPLAIN = (
    "Закрытие ниже SMA200",
    "Нисходящее состояние Volatility Stop с ATR20 × 2",
    "Отношение к SPY ниже SMA100 отношения",
    "MACD (12, 26) ниже сигнальной EMA9",
    "−DI14 выше +DI14",
    "Chaikin Money Flow за 21 сессию ниже нуля",
    "Закрытие SPY ниже собственной SMA200",
)


def archive_compression(payload):
    return "gzip" if payload.startswith(b"\x1f\x8b") else None


@st.cache_data(max_entries=1, show_spinner="Расчёт индикаторов…")
def calculate(payload, tickers, session):
    # The cache key advances at the finality cutoff of each trading session.
    cutoff = session.tz_localize("UTC") + pd.Timedelta(days=1)
    return archive_signals(read_bars(payload), tickers, cutoff)[1]


def color(value):
    return MISSING if pd.isna(value) else GREEN if value else RED


def shade_missing(table):
    return table.style.map(lambda value: "color: #717985" if value == MISSING else "",
                           subset=list(NAMES))


st.title("Technical Risk Monitor")
archive = Path(__file__).resolve().parents[1] / "data" / "daily_prices.csv.gz"
with st.expander("Источник котировок и обновление"):
    upload = st.file_uploader("Загрузить исторические цены (CSV)", type=["csv"])
if upload is not None:
    csv_bytes, source = upload.getvalue(), "Загруженный CSV"
elif archive.exists():
    csv_bytes, source = archive.read_bytes(), "Встроенный исторический архив"
else:
    st.error("Архив котировок недоступен. Загрузите CSV.")
    st.stop()

watch = tuple(sorted(registry().query("enabled and technical_enabled").ticker))
last, _, _ = session_state(None, pd.Timestamp.now(tz="UTC"))
try:
    results = calculate(csv_bytes, watch, last)
except (KeyError, ValueError, OSError) as exc:
    st.error(f"Не удалось обработать данные: {exc}")
    st.stop()

st.caption(f"{source} · Сессия {last:%d.%m.%Y} · {len(watch)} активных тикеров")
summary = pd.DataFrame(
    [[ticker, *(color(value) for value in results[ticker][0].loc[last])] for ticker in watch],
    columns=["Ticker", *NAMES],
)
indicator = st.selectbox("Индикатор для фильтра", ["Любой", *NAMES])
selection = st.radio("Цвет", ["Все", RED, GREEN, MISSING], horizontal=True,
                     format_func=lambda item: "Серый (N/A)" if item == MISSING else item,
                     key="technical_status_filter")
if selection != "Все":
    columns = list(NAMES) if indicator == "Любой" else [indicator]
    summary = summary.loc[summary[columns].eq(selection).any(axis=1)]
st.dataframe(shade_missing(summary), hide_index=True, use_container_width=True,
             column_config={name: st.column_config.TextColumn(width="small") for name in summary})
st.download_button("Экспорт сводки CSV", summary.to_csv(index=False).encode("utf-8-sig"),
                   file_name="technical_risk_summary.csv", mime="text/csv")
with st.expander("Правила светофоров"):
    st.caption("🔴 Условия ниже. 🟢 Для VSTOP это восходящее состояние, для остальных — обратное условие, включая равенство. :gray[●] Данные отсутствуют, некорректны или устарели. При равенстве цены и границы VSTOP сохраняет предыдущее состояние.")
    st.table(pd.DataFrame({"Индикатор": NAMES, "Красный": EXPLAIN}))

st.subheader("Карточка акции")
ticker = st.selectbox("Тикер", watch)
votes, prices, sma, _ = results[ticker]
day = st.date_input("Дата анализа", value=last.date(), min_value=votes.index[0].date(),
                    max_value=last.date())
day = votes.index.asof(pd.Timestamp(day))
st.caption(f"Сессия {day:%d.%m.%Y}")
states = votes.loc[day]
st.metric("Красных сигналов", f"{int(states.eq(False).sum())} / {int(states.notna().sum())}"
          if states.notna().any() else "н/д")
st.dataframe(shade_missing(pd.DataFrame([[color(value) for value in states]], columns=NAMES)),
             hide_index=True)
recent = prices.loc[:day].tail(450)
fig = go.Figure()
fig.add_scatter(x=recent.index, y=recent, name="Adj close")
fig.add_scatter(x=recent.index, y=sma.reindex(recent.index), name="SMA200")
fig.update_layout(height=360, margin=dict(l=10, r=10, t=25, b=10), title=f"{ticker} · цена и SMA200")
st.plotly_chart(fig, use_container_width=True)

st.subheader("История светофоров")
history = votes.loc[:day].apply(lambda column: column.map(color))
history.insert(0, "Красных", votes.loc[:day].eq(False).sum(axis=1))
changes = history.ne(history.shift()).any(axis=1) & votes.loc[:day].notna().any(axis=1)
st.dataframe(shade_missing(history.loc[changes].iloc[::-1].head(40)), use_container_width=True)
st.download_button("Скачать историю сигналов", history.to_csv(index_label="Дата").encode("utf-8-sig"),
                   file_name=f"{ticker}_signal_history.csv", mime="text/csv")

@st.cache_data(max_entries=1, show_spinner=False)
def research_bars(csv_bytes):
    parts = (chunk.loc[chunk.ticker.eq(RESEARCH)]
             for chunk in pd.read_csv(io.BytesIO(csv_bytes), compression=archive_compression(csv_bytes), chunksize=100_000))
    return pd.concat(parts, ignore_index=True)

render_sma_monitor(research_bars(csv_bytes), RESEARCH, source,
                   archive.with_name('sma_strategy_ledger.jsonl'), published=upload is None)
