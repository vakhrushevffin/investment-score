"""Historical QQQ research based on the approved QR contract."""
from pathlib import Path

import pandas as pd
import streamlit as st

import plotly.graph_objects as go

from engine.historical_analytics import high_low

from engine import strategy_research as qr
from engine.drawdown import history, summary as drawdown_summary
from engine.sma_strategy_ui import render_legacy_details, STRATEGY_COLORS, display_chart, trades_chart
from engine.research_freshness import session_state
from engine.strategy_publication import file_hash, published_snapshot, read_snapshot

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


@st.cache_data(max_entries=4, show_spinner="Расчёт исторических моделей QQQ")
def calculate(path, checksum, start, end, rate, contract, models, capital, engine_hash, vm20):
    if file_hash(path) != checksum:
        raise ValueError("Снимок изменился во время чтения")
    q = read_snapshot(path, start, end)
    return qr.run(q, rate, start=start, end=end, vm20=vm20), qr.signals(q).loc[start:end, "RV21"], q.close


@st.cache_data(max_entries=2, show_spinner=False)
def snapshot_dates(path, checksum):
    if file_hash(path) != checksum:
        raise ValueError("Снимок изменился во время чтения")
    return pd.DatetimeIndex(pd.read_csv(path, usecols=["date"], parse_dates=["date"]).date).sort_values()


@st.cache_data(max_entries=2, show_spinner=False)
def archive_hash(path, modified, size):
    return file_hash(Path(path))


@st.cache_data(max_entries=2, show_spinner=False)
def legacy_bars(path, checksum):
    if file_hash(path) != checksum:
        raise ValueError("Архив изменился во время чтения")
    return qr.load_qqq(path)


def history_card(ops, label, end):
    """Summarize only fills already present in the selected historical simulation."""
    through = pd.Timestamp(end)
    title = f"QQQ · {label} · Историческая симуляция по {through:%d.%m.%Y}"
    if ops.empty:
        return f'<div style="background:#eef2f7;color:#334155;border-radius:12px;padding:18px">{title}<br><strong>За период сделок не было</strong></div>'
    row = ops.iloc[-1]
    date = pd.Timestamp(row.Date)
    if date > through:
        raise ValueError("Дата операции за пределами снимка")
    text, color, bg = {"BUY": ("▲ Покупка", "#006443", "#E4F8EE"),
                       "SELL": ("▼ Продажа", "#AD1839", "#FFEAF0")}[row.Side]
    size = row.Nominal / row.Opening_Equity * 100
    volume = f"{size:.2f}".replace(".", ",") + "%" if size >= .005 else "&lt;0,01%"
    previous = 0 if len(ops) == 1 else ops.iloc[-2].Target
    shift = 100 * (row.Target - previous)
    if abs(shift) < .005:
        change = "цель без изменений" if abs(shift) < 1e-10 else "сдвиг менее 0,01 п.п."
    else:
        change = f"{shift:+.2f} п.п.".replace(".", ",")
    target = f"{previous:.2%} → {row.Target:.2%}".replace(".", ",")
    if date < through:
        heading = f"На {through:%d.%m.%Y} сделок не было"
        detail = f"Последняя модельная сделка · {date:%d.%m.%Y} · {text}"
        bg, color = "#F1F4F8", "#344054"
    else:
        heading = f"{text} · {date:%d.%m.%Y}"
        detail = "Модельная сделка в последнюю сессию периода"
    return (
        f'<section style="margin:8px 0 18px;padding:18px 22px;background:{bg};border-left:5px solid {color};border-radius:12px;color:{color};line-height:1.6">'
        f'<div style="font-size:14px;font-weight:600">{title}</div>'
        f'<div style="font-size:clamp(19px,2vw,27px);font-weight:750">{heading}</div>'
        f'<div style="font-weight:600">{detail}</div>'
        f'<div style="display:flex;gap:6px 26px;flex-wrap:wrap;margin-top:8px;color:#182230">'
        f'<span>Объём сделки <b>{volume}</b> капитала</span>'
        f'<span>Целевая доля <b>{target}</b> ({change})</span>'
        f'<span>Цена исполнения <b>${row.Open:,.2f}</b></span></div></section>'
    )


st.title("Strategy Research Monitor")
st.caption("QQQ · Историческое моделирование · QR-001.5.0 и расширение VM20")
vm20 = st.radio("Volatility Managed", ["VM20 · шаг 20 п.п.", "VM · исходная"], horizontal=True).startswith("VM20")
names = dict(qr.MODELS)
if vm20:
    names.update(M3="SMA50 VM20", M4="SMA200 VM20")
    st.caption("Целевая доля от 0 до 100% с шагом 20 п.п. Позиция меняется только при смене уровня. Размер сделки может отличаться от шага. На полной контрольной истории сделок меньше, просадки глубже.")
source = st.radio("Снимок", ["Опубликованные данные", "Контрольный QR-001.5.0"], horizontal=True)
period = st.selectbox("Исторический период", ["Вся история", "1 год", "3 года", "5 лет", "10 лет"])
rate = st.selectbox("Условные издержки, б.п.", qr.RATES)

try:
    if source == "Опубликованные данные":
        path, manifest = published_snapshot(DATA)
        checksum = manifest["files"][path.name]
        end = manifest["through"]
        price_archive = DATA / "daily_prices.csv.gz"
        try:
            stat = price_archive.stat()
            same_archive = archive_hash(str(price_archive), stat.st_mtime_ns, stat.st_size) == manifest["source_archive_sha256"]
        except OSError:
            same_archive = False
        if same_archive:
            expected, missing, freshness = session_state(end, pd.Timestamp.now(tz="UTC"))
            if freshness == "CURRENT":
                st.caption(f"Данные актуальны на {pd.Timestamp(end):%d.%m.%Y}")
            else:
                st.warning(f"Последнее проверенное наблюдение: {pd.Timestamp(end):%d.%m.%Y}. Данные не подтверждены как актуальные.")
        else:
            st.warning(f"Архив котировок не подтверждён. Последний проверенный снимок: {pd.Timestamp(end):%d.%m.%Y}.")
    else:
        path = ROOT / "tests/fixtures/qr001/qqq.csv.gz"
        checksum = qr.CONTROL_SHA256
        end = qr.END
        st.caption(f"Замороженный снимок по {pd.Timestamp(end):%d.%m.%Y}")
    cutoff = pd.Timestamp(qr.START) if period == "Вся история" else (
        pd.Timestamp(end) - pd.DateOffset(years=int(period.split()[0]))
    )
    # Use the actual snapshot dates and leave the entire prefix for warm-up.
    dates = snapshot_dates(path, checksum)
    position = dates.searchsorted(cutoff)
    if position >= len(dates) or dates[position] >= pd.Timestamp(end):
        raise ValueError("Недостаточно сессий в выбранном периоде")
    start = dates[position].date().isoformat()
    results, rv21, full_close = calculate(path, checksum, start, end, rate,
                                      (qr.CONTRACT, qr.METHODOLOGY), tuple(names.items()), qr.CAPITAL, file_hash(Path(qr.__file__)), vm20)
    close = full_close.loc[start:end]
    bars = legacy_bars(price_archive, manifest["source_archive_sha256"]) if source == "Опубликованные данные" and same_archive else None
except (OSError, ValueError, KeyError, EOFError) as error:
    st.error(f"Проверенный результат для выбранного снимка недоступен. {error}")
    st.stop()

st.caption(f"Период расчёта {pd.Timestamp(start):%d.%m.%Y}–{pd.Timestamp(end):%d.%m.%Y} · начальный капитал {qr.CAPITAL:,.0f} USD")
labels = list(names.values())
selection = st.multiselect("Торговые стратегии на графиках", labels, default=labels)
show = {model: result for model, result in results.items() if names[model] in selection}
tab_summary, tab_risk, tab_events = st.tabs(["Торговые стратегии", "Риск и экспозиция", "Сделки"])
with tab_summary:
    rows = []
    for model, (daily, _, summary, _) in results.items():
        rows.append({"Стратегия": names[model], "Сделок": summary["Operations"], "Капитал, USD": summary["End_USD"],
                     "Доходность, %": summary["Total_Return"] * 100, "CAGR, %": summary["CAGR"] * 100,
                     "Max DD, %": summary["Max_Drawdown"] * 100, "Текущая просадка, %": daily.Drawdown.iloc[-1] * 100,
                     "Calmar": summary["Calmar"], "Sharpe": summary["Sharpe"],
                     "Волатильность, %": summary["Volatility"] * 100,
                     "Макс. под пиком, сессий": summary["Longest_Underwater"],
                     "Макс. восстановление, сессий": summary["Longest_Recovery"]})
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    if show:
        st.subheader("Equity Curve")
        show_hwm = st.checkbox("Показать High Water Mark на графике капитала")
        chart = go.Figure()
        for model, (daily, _, _, _) in show.items():
            name = names[model]
            chart.add_scatter(x=daily.index, y=daily.Equity_USD, name=name, line_color=STRATEGY_COLORS[model])
            if show_hwm:
                chart.add_scatter(x=daily.index, y=daily.Peak_USD, name=f"{name} HWM",
                                  line={"dash": "dot", "color": STRATEGY_COLORS[model]})
        # The initial marker belongs to the first real session, before any fill.
        chart.add_scatter(x=[pd.Timestamp(start)], y=[qr.CAPITAL], mode="markers",
                          marker_color="#64748B", name="До первой операции")
        display_chart(chart, "USD")
        st.subheader("Drawdown Analytics")
        drawdowns = go.Figure()
        for m, result in show.items():
            dd = result[0].Drawdown * 100
            drawdowns.add_scatter(x=dd.index, y=dd, name=names[m], line_color=STRATEGY_COLORS[m])
        display_chart(drawdowns, "Просадка, %")
with tab_risk:
    model = st.selectbox("Стратегия для анализа просадок", list(names), format_func=names.get)
    st.dataframe(results[model][3], hide_index=True)
    price_risk = drawdown_summary(history(close))
    st.caption(f"QQQ · просадка цены от максимума периода: {price_risk['current_drawdown']:.2%}. Дивиденды в ценовой ряд не включены.")
    if bars is not None:
        market = bars.set_index(pd.to_datetime(bars.date)).sort_index().loc[start:end]
        decline = high_low(market.high, market.low)
        st.caption(f"QQQ · High → Low разных сессий: {decline.min():.2%}.")
    st.subheader("Exposure")
    managed = st.selectbox("Стратегия для анализа экспозиции", list(names), format_func=names.get)
    daily, _, summary, _ = results[managed]
    exposure = go.Figure()
    for field, label, dash in [("Target", "Целевая", "dot"), ("Exposure", "Фактическая", "solid")]:
        exposure.add_scatter(x=daily.index, y=daily[field] * 100, name=label,
                             line=dict(color=STRATEGY_COLORS[managed], dash=dash))
    display_chart(exposure, "Экспозиция, %")
    st.caption(f"Оборот за выбранный период {summary['Turnover']:.2f} × среднего капитала. "
               f"Условные издержки {summary['Costs_USD']:,.2f} USD.")
    st.subheader("RV21")
    display_chart(go.Figure(go.Scatter(x=rv21.index, y=rv21 * 100, name="RV21", line_color="#475569")), "Годовая волатильность, %")
with tab_events:
    st.subheader("Сделки QQQ")
    model = st.selectbox("Стратегия в журнале", list(names), format_func=names.get)
    operations = results[model][1]
    st.markdown(history_card(operations, names[model], end), unsafe_allow_html=True)
    st.caption("QQQ — закрытие. SMA50 и SMA200 рассчитаны с предысторией. Треугольники — модельные сделки по цене открытия, включая частичные изменения позиции.")
    chart = trades_chart(close, operations, model, names[model])
    for window, key in ((50, "M1"), (200, "M2")):
        average = full_close.rolling(window).mean().loc[start:end]
        chart.add_scatter(x=average.index, y=average, mode="lines", name=f"SMA{window}",
                          line=dict(color=STRATEGY_COLORS[key], width=1.8))
    # Keep execution markers above both moving averages.
    chart.data = chart.data[:1] + chart.data[-2:] + chart.data[1:-2]
    chart.update_traces(selector=dict(name="QQQ · закрытие"), line_color="#404040")
    display_chart(chart, "QQQ, USD")
    filtered = operations.copy()
    filtered.insert(0, "Стратегия", names[model])
    filtered.insert(1, "Объём, % капитала", 100 * filtered.Nominal / filtered.Opening_Equity)
    st.caption(f"Сделок в периоде {len(filtered)}. Сокращения и наращивания долей учитываются отдельно.")
    st.dataframe(filtered.iloc[::-1], hide_index=True)
    st.download_button("Скачать CSV сделок стратегии", filtered.to_csv(index=False),
                       f"{model}_{'VM20' if vm20 and model in ('M3', 'M4') else 'QR'}_{rate}bps_{start}_{end}_{checksum[:12]}.csv", mime="text/csv")

    if bars is not None:
        with st.expander("График сигналов и журнал SMA · legacy v2.6"):
            render_legacy_details(bars, "QQQ", DATA / "sma_strategy_ledger.jsonl",
                                  start=start, end=end, bps=rate)
