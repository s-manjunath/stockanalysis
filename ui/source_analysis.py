"""XSource Analysis: onboard a handle, review its record, approve it for the Stock Board."""
from __future__ import annotations

import streamlit as st

from ui import common, onboarding, performance, review

VIEWS = {"Onboarding": onboarding, "Review": review, "Performance": performance}

source, store = common.page_context()
common.header("XSource Analysis",
              f"How each {source.label} handle's stock calls performed, and which handles feed the Stock Board.")
# Only the chosen view runs, so one view stopping early never blanks the others.
view = st.segmented_control("View", list(VIEWS), default="Onboarding", required=True,
                            key="analysis_view", label_visibility="collapsed")
VIEWS[view].render(source, store)
