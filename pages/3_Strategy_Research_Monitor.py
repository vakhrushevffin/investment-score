"""Historical QQQ research based on the approved QR contract."""
from pathlib import Path

import pandas as pd
import streamlit as st

from engine import strategy_research as qr
from engine.research_freshness import session_state
from engine.strategy_publication import file_hash, published_snapshot, read_snapshot

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


@st.cache_data(max_entries=4, show_spinner="Расчёт исторических моделей QQQ")
def calculate(path, checksum, end, rate):
    if file_hash(path) != checksum:
        raise ValueError("Снимок изменился во время чтения")
    q = read_snapshot(path, qr.START, end)
    return qr.run(q, rate, end=end), qr.describe(q).loc[qr.START:end]


@st.cache_data(max_entries=2, show_spinner=False)
def archive_hash(path, modified, size):
    return file_hash(Path(path))


st.title("Strategy Research Monitor")
st.caption("QQQ · Research Validation Contract · QR-001.5.0")
source = st.radio("Снимок", ["Опубликованные данные", "Контрольный QR-001.5.0"], horizontal=True)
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
            st.caption(f"Последняя ожидаемая сессия {expected:%d.%m.%Y} · Пропущено {len(missing)} · {freshness}")
        else:
            st.warning("Архив котировок не подтверждён манифестом. Показан последний проверенный снимок.")
    else:
        path = ROOT / "tests/fixtures/qr001/qqq.csv.gz"
        checksum = qr.CONTROL_SHA256
        end = qr.END
    results, indicators = calculate(path, checksum, end, rate)
except (OSError, ValueError, KeyError, EOFError) as error:
    st.error(f"Проверенный результат для выбранного снимка недоступен. {error}")
    st.stop()

st.caption(f"Исторический период 03.01.2000–{pd.Timestamp(end):%d.%m.%Y} · SHA-256 {checksum}")
labels = list(qr.MODELS.values())
selection = st.multiselect("Модели на графиках", labels, default=labels)
show = {model: result for model, result in results.items() if qr.MODELS[model] in selection}
window = st.selectbox("Окно графиков", ["Вся история", "10 лет", "5 лет", "1 год"])
start = qr.START if window == "Вся история" else str(
    (pd.Timestamp(end) - pd.DateOffset(years=int(window.split()[0]))).date()
)

tab_summary, tab_risk, tab_events = st.tabs(["Модели", "Риск и экспозиция", "Модельные операции"])
with tab_summary:
    rows = []
    for model, (daily, _, summary, _) in results.items():
        rows.append({"Модель": qr.MODELS[model], "Капитал, USD": summary["End_USD"],
                     "Доходность, %": summary["Total_Return"] * 100, "CAGR, %": summary["CAGR"] * 100,
                     "Max DD, %": summary["Max_Drawdown"] * 100, "Текущая просадка, %": daily.Drawdown.iloc[-1] * 100,
                     "Calmar": summary["Calmar"], "Sharpe": summary["Sharpe"],
                     "Волатильность, %": summary["Volatility"] * 100,
                     "Макс. под пиком, сессий": summary["Longest_Underwater"],
                     "Макс. восстановление, сессий": summary["Longest_Recovery"]})
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    if show:
        st.subheader("Виртуальный капитал, USD")
        st.line_chart(pd.DataFrame({qr.MODELS[m]: r[0].Equity_USD for m, r in show.items()}).loc[start:])
        st.subheader("Просадка от исторического максимума, %")
        st.line_chart(pd.DataFrame({qr.MODELS[m]: r[0].Drawdown * 100 for m, r in show.items()}).loc[start:])
with tab_risk:
    st.subheader("RV21")
    st.line_chart(indicators.loc[start:, "RV21"] * 100, y_label="Годовая волатильность, %")
    st.subheader("Dual Trend")
    st.caption("A — выше обеих SMA. B — выше SMA200. C — выше SMA50. D — ниже обеих. Равенство входит в верхнее состояние.")
    st.dataframe(indicators.loc[start:, ["Dual Trend"]].iloc[::-1])
    model = st.selectbox("Модель для анализа просадок", list(qr.MODELS), format_func=qr.MODELS.get)
    st.dataframe(results[model][3], hide_index=True)
    managed = st.selectbox("Модель для анализа экспозиции", ["M3", "M4"], format_func=qr.MODELS.get)
    daily, _, summary, _ = results[managed]
    st.line_chart(daily.loc[start:, ["Target", "Exposure"]] * 100, y_label="Экспозиция, %")
    st.caption(f"Оборот за весь период {summary['Turnover']:.2f} × среднего капитала. "
               f"Условные издержки {summary['Costs_USD']:,.2f} USD.")
with tab_events:
    model = st.selectbox("Модель в журнале", list(qr.MODELS), format_func=qr.MODELS.get)
    operations = results[model][1]
    filtered = operations.loc[operations.Date.ge(pd.Timestamp(start))] if not operations.empty else operations
    st.caption(f"Операций в окне {len(filtered)}. Сокращения и наращивания долей учитываются отдельно.")
    st.dataframe(filtered.iloc[::-1], hide_index=True)
    st.download_button("Скачать CSV операций модели", filtered.to_csv(index=False),
                       f"{model}_{rate}bps_{end}_{checksum[:12]}.csv", mime="text/csv")
