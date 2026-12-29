import streamlit as st
st.set_page_config(page_title='Investment Score',page_icon='📊',layout='wide')
from engine.qr006_review_queue import warning_text
try:
    message = warning_text()
    if message.startswith("Требует проверки"):
        st.sidebar.warning(message)
    else:
        st.sidebar.caption(message)
except (OSError, ValueError, TypeError, KeyError):
    st.sidebar.error("Требует проверки: журнал QR-006 недоступен или повреждён.")
st.navigation([
    st.Page('ui/fundamental_analysis.py',title='Fundamental Analysis',default=True),
    st.Page('pages/1_Technical_Risk_Monitor.py',title='Technical Risk Monitor'),
    st.Page('pages/3_Strategy_Research_Monitor.py',title='Strategy Research Monitor'),
    st.Page('pages/2_Options_Market_Monitor.py',title='Options Market Monitor'),
    st.Page('ui/qr006_data_quality.py',title='Контроль качества данных'),
]).run()
