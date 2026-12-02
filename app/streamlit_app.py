"""F&O Radar: Streamlit entry point. Reads only what the daily job wrote; never fetches anything.

  streamlit run app/streamlit_app.py
  FNO_DATA_DIR=sample_data streamlit run app/streamlit_app.py   # after: python run_all.py --sample --daily
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="F&O Radar", page_icon=":material/radar:", layout="wide")

pages = [
    st.Page("views/home.py", title="F&O Radar", default=True),
    st.Page("views/event.py", title="Event", url_path="event"),
    st.Page("views/company.py", title="Company", url_path="company"),
    st.Page("views/status.py", title="Data status", url_path="status"),
    st.Page("views/ban_study.py", title="F&O ban study", url_path="ban-study"),
]
st.navigation(pages, position="hidden").run()
