"""Read-only diagnostics. No data fetching, no financial computation."""
import streamlit as st
from engine.qr006_review_queue import load, pending, warning_text

st.title("Контроль качества данных")
st.caption("QR-006 · диагностическая очередь. Отсутствие предупреждения не подтверждает полноту данных.")
try:
    rows = load()
    open_items = pending(rows)
except (OSError, ValueError, TypeError, KeyError):
    st.error("Требует проверки: журнал недоступен или повреждён. Восстановите проверенную копию.")
    st.stop()
if open_items:
    st.warning(warning_text(rows=rows))
    st.dataframe([{"Тикер":r["ticker"],"Причина":r["reason"],"Ссылка на проверку":r["evidence"],
                   "Дата источника":r["source_date"]} for r in open_items], hide_index=True)
else:
    st.info("Нет открытых исключений. Полнота данных не подтверждена.")
with st.expander("История изменений"):
    st.dataframe(rows, hide_index=True)
st.caption("Live-архивирование выключено. Запись и исправления выполняются вне интерфейса.")
