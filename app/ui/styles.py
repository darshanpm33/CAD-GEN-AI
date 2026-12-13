"""CADGEN AI design system — commercial engineering palette, layout, and responsive rules."""

from __future__ import annotations

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

:root {
    --cad-primary: #2563EB;
    --cad-primary-hover: #1D4ED8;
    --cad-primary-soft: #EFF6FF;
    --cad-navy: #14213D;
    --cad-navy-2: #1E2F54;
    --cad-bg: #F5F7FB;
    --cad-card: #FFFFFF;
    --cad-text: #172033;
    --cad-muted: #64748B;
    --cad-border: #E2E8F0;
    --cad-border-strong: #CBD5E1;
    --cad-success: #16A34A;
    --cad-success-bg: #F0FDF4;
    --cad-warning: #D97706;
    --cad-warning-bg: #FFFBEB;
    --cad-error: #DC2626;
    --cad-error-bg: #FEF2F2;
    --cad-radius: 12px;
}

/* Base Canvas & Typography */
html, body, .stApp {
    background-color: var(--cad-bg) !important;
    color: var(--cad-text) !important;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
    overflow-x: hidden;
}

[data-testid="stAppViewContainer"],
[data-testid="stHeader"] {
    background-color: var(--cad-bg) !important;
}

[data-testid="stAppViewContainer"] [data-testid="stMainBlockContainer"] {
    max-width: 1360px !important;
    padding-top: 3.75rem !important;
    padding-bottom: 2.5rem !important;
    padding-left: 2rem !important;
    padding-right: 2rem !important;
}

[data-testid="stHeader"] {
    background: rgba(245, 247, 251, 0.85) !important;
    backdrop-filter: blur(6px);
}

code, pre, .stCode, [data-testid="stCodeBlock"] {
    font-family: 'JetBrains Mono', monospace !important;
}

[data-testid="stMainBlockContainer"] p,
[data-testid="stMainBlockContainer"] li,
[data-testid="stMainBlockContainer"] label,
[data-testid="stMainBlockContainer"] h2,
[data-testid="stMainBlockContainer"] h3,
[data-testid="stMainBlockContainer"] h4 {
    color: var(--cad-text);
}

/* Dark Navy Sidebar (#14213D) */
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #14213D 0%, #0F1A31 100%) !important;
    border-right: 1px solid #1E2F54 !important;
}

[data-testid="stSidebar"] p,
[data-testid="stSidebar"] label,
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] span,
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] strong {
    color: #E2E8F0 !important;
}

[data-testid="stSidebar"] code {
    background-color: rgba(255, 255, 255, 0.14) !important;
    color: #F8FAFC !important;
    border-radius: 4px;
    padding: 1px 5px;
}

[data-testid="stSidebar"] [data-baseweb="select"] > div {
    background-color: rgba(255, 255, 255, 0.10) !important;
    border-color: rgba(148, 163, 184, 0.38) !important;
}

[data-testid="stSidebar"] [data-baseweb="select"] span,
[data-testid="stSidebar"] [data-baseweb="select"] div,
[data-testid="stSidebar"] [data-baseweb="select"] svg {
    color: #F8FAFC !important;
    fill: #F8FAFC !important;
}

[data-testid="stSidebar"] .stCaption,
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] * {
    color: #94A3B8 !important;
}

[data-testid="stSidebar"] hr {
    border-color: rgba(148, 163, 184, 0.22) !important;
    margin: 0.75rem 0 !important;
}

/* Sidebar Brand Card */
.sidebar-brand {
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(148, 163, 184, 0.2);
    border-radius: 12px;
    padding: 14px 14px 12px 14px;
    margin-bottom: 12px;
}
.sidebar-brand-title {
    font-size: 1.15rem;
    font-weight: 700;
    letter-spacing: 0.02em;
    color: #FFFFFF !important;
    margin: 0;
}
.sidebar-brand-sub {
    font-size: 0.76rem;
    color: #CBD5E1 !important;
    margin-top: 4px;
    line-height: 1.35;
}

/* Sidebar Navigation Radio */
[data-testid="stSidebar"] [data-testid="stRadio"] > label {
    font-size: 0.72rem !important;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #94A3B8 !important;
    font-weight: 600 !important;
    margin-bottom: 6px !important;
}

[data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] {
    gap: 4px !important;
}

[data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] label {
    background: transparent !important;
    border: 1px solid transparent !important;
    border-radius: 8px !important;
    padding: 8px 10px !important;
    margin: 0 !important;
    transition: background-color 0.15s ease, border-color 0.15s ease;
    cursor: pointer !important;
}

[data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] label:hover {
    background: rgba(255, 255, 255, 0.08) !important;
    border-color: rgba(148, 163, 184, 0.25) !important;
}

[data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked) {
    background: #2563EB !important;
    border-color: #3B82F6 !important;
}

[data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked) * {
    color: #FFFFFF !important;
    font-weight: 600 !important;
}

/* Sidebar Active Context Pill */
.sidebar-status-card,
.sidebar-status-card * {
    color: #F8FAFC !important;
}
.sidebar-status-card {
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-radius: 10px;
    padding: 10px 12px;
    font-size: 0.8rem;
    line-height: 1.45;
}
.sidebar-status-card strong {
    color: #FFFFFF !important;
}

/* Sidebar Collapse Button Accessibility */
[data-testid="collapsedControl"],
[data-testid="stSidebarCollapseButton"] button {
    background-color: #FFFFFF !important;
    border: 1px solid var(--cad-border-strong) !important;
    color: var(--cad-navy) !important;
    border-radius: 8px !important;
}
[data-testid="stSidebar"] [data-testid="stSidebarCollapseButton"] button {
    background-color: rgba(255, 255, 255, 0.12) !important;
    border-color: rgba(255, 255, 255, 0.25) !important;
    color: #FFFFFF !important;
}

/* Top Page Header */
.cadgen-header {
    background: linear-gradient(135deg, #14213D 0%, #1E3A6E 100%);
    color: #FFFFFF;
    padding: 18px 22px;
    border-radius: 14px;
    margin-bottom: 18px;
    border: 1px solid rgba(37, 99, 235, 0.35);
    box-shadow: 0 4px 14px rgba(20, 33, 61, 0.10);
}
.cadgen-header-kicker {
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #93C5FD !important;
    margin-bottom: 4px;
}
.cadgen-header h1 {
    color: #FFFFFF !important;
    font-size: 1.42rem !important;
    font-weight: 700 !important;
    margin: 0 !important;
    line-height: 1.25 !important;
}
.cadgen-header p {
    color: #E2E8F0 !important;
    font-size: 0.88rem !important;
    margin: 5px 0 0 0 !important;
    line-height: 1.45 !important;
}

/* Surface Cards */
.eng-card {
    background: var(--cad-card);
    border: 1px solid var(--cad-border);
    border-radius: var(--cad-radius);
    padding: 16px 18px;
    margin-bottom: 14px;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}
.eng-card-title {
    font-size: 0.8rem;
    font-weight: 700;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: var(--cad-navy) !important;
    border-bottom: 1px solid var(--cad-border);
    padding-bottom: 8px;
    margin-bottom: 10px;
}

.section-header-bar {
    display: flex;
    align-items: center;
    gap: 10px;
    margin: 4px 0 10px 0;
}
.section-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: var(--cad-primary-soft);
    color: var(--cad-primary) !important;
    border: 1px solid #BFDBFE;
    border-radius: 6px;
    font-size: 0.74rem;
    font-weight: 700;
    padding: 2px 8px;
}
.section-title {
    font-size: 1.02rem;
    font-weight: 700;
    color: var(--cad-text) !important;
}

/* KPI Metric Boxes */
.kpi-card {
    background: var(--cad-card);
    border: 1px solid var(--cad-border);
    border-radius: var(--cad-radius);
    padding: 14px 16px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}
.kpi-label {
    font-size: 0.74rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--cad-muted) !important;
}
.kpi-value {
    font-size: 1.38rem;
    font-weight: 700;
    color: var(--cad-text) !important;
    margin-top: 4px;
}
.kpi-sub {
    font-size: 0.78rem;
    color: var(--cad-muted) !important;
    margin-top: 2px;
}

/* Streamlit bordered containers */
[data-testid="stVerticalBlockBorderWrapper"] {
    background-color: var(--cad-card) !important;
    border: 1px solid var(--cad-border) !important;
    border-radius: var(--cad-radius) !important;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04) !important;
}

/* Metric widget styling */
[data-testid="stMetric"] {
    background: var(--cad-card) !important;
    border: 1px solid var(--cad-border) !important;
    border-radius: 10px !important;
    padding: 10px 14px !important;
}
[data-testid="stMetricLabel"] * {
    color: var(--cad-muted) !important;
    font-size: 0.78rem !important;
    font-weight: 600 !important;
}
[data-testid="stMetricValue"] * {
    color: var(--cad-text) !important;
    font-weight: 700 !important;
}

/* Status Badges */
.badge {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 700;
    letter-spacing: 0.03em;
    margin-right: 6px;
}
.badge-green { background: var(--cad-success-bg); color: var(--cad-success) !important; border: 1px solid #BBF7D0; }
.badge-yellow { background: var(--cad-warning-bg); color: var(--cad-warning) !important; border: 1px solid #FDE68A; }
.badge-red { background: var(--cad-error-bg); color: var(--cad-error) !important; border: 1px solid #FECACA; }
.badge-blue { background: var(--cad-primary-soft); color: var(--cad-primary) !important; border: 1px solid #BFDBFE; }

/* Disclaimer Banner */
.disclaimer-box {
    background: var(--cad-warning-bg);
    border: 1px solid #FCD34D;
    border-left: 4px solid var(--cad-warning);
    border-radius: 10px;
    padding: 11px 14px;
    color: #78350F !important;
    font-size: 0.84rem;
    margin: 12px 0 4px 0;
    line-height: 1.45;
}
.disclaimer-box strong {
    color: #78350F !important;
}

/* Buttons: Always high contrast */
.stButton > button,
.stDownloadButton > button {
    border-radius: 8px !important;
    font-weight: 600 !important;
    font-size: 0.86rem !important;
    min-height: 40px !important;
    padding: 0.45rem 0.9rem !important;
    transition: all 0.15s ease !important;
    white-space: normal !important;
    line-height: 1.25 !important;
}

/* Primary Buttons (#2563EB background, white text — includes FormSubmitButton) */
.stButton > button[kind="primary"],
.stButton > button[data-testid="stBaseButton-primary"],
.stDownloadButton > button[kind="primary"],
.stDownloadButton > button[data-testid="stBaseButton-primary"],
[data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"],
[data-testid="stFormSubmitButton"] button[data-testid="stBaseButton-primaryFormSubmit"],
button[data-testid="stBaseButton-primaryFormSubmit"] {
    background-color: var(--cad-primary) !important;
    border: 1px solid var(--cad-primary) !important;
    color: #FFFFFF !important;
}
.stButton > button[kind="primary"] *,
.stButton > button[data-testid="stBaseButton-primary"] *,
.stDownloadButton > button[kind="primary"] *,
.stDownloadButton > button[data-testid="stBaseButton-primary"] *,
[data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"] *,
[data-testid="stFormSubmitButton"] button[data-testid="stBaseButton-primaryFormSubmit"] *,
button[data-testid="stBaseButton-primaryFormSubmit"] * {
    color: #FFFFFF !important;
}
.stButton > button[kind="primary"]:hover,
.stButton > button[data-testid="stBaseButton-primary"]:hover,
.stDownloadButton > button[kind="primary"]:hover,
.stDownloadButton > button[data-testid="stBaseButton-primary"]:hover,
[data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"]:hover,
[data-testid="stFormSubmitButton"] button[data-testid="stBaseButton-primaryFormSubmit"]:hover,
button[data-testid="stBaseButton-primaryFormSubmit"]:hover {
    background-color: var(--cad-primary-hover) !important;
    border-color: var(--cad-primary-hover) !important;
}

/* Secondary Buttons (Crisp white surface, navy text, subtle border) */
.stButton > button[kind="secondary"],
.stButton > button[data-testid="stBaseButton-secondary"],
.stDownloadButton > button[kind="secondary"],
.stDownloadButton > button[data-testid="stBaseButton-secondary"] {
    background-color: #FFFFFF !important;
    border: 1px solid var(--cad-border-strong) !important;
    color: var(--cad-text) !important;
}
.stButton > button[kind="secondary"] *,
.stButton > button[data-testid="stBaseButton-secondary"] *,
.stDownloadButton > button[kind="secondary"] *,
.stDownloadButton > button[data-testid="stBaseButton-secondary"] * {
    color: var(--cad-text) !important;
}
.stButton > button[kind="secondary"]:hover,
.stButton > button[data-testid="stBaseButton-secondary"]:hover,
.stDownloadButton > button[kind="secondary"]:hover,
.stDownloadButton > button[data-testid="stBaseButton-secondary"]:hover {
    background-color: var(--cad-primary-soft) !important;
    border-color: var(--cad-primary) !important;
}
.stButton > button[kind="secondary"]:hover *,
.stButton > button[data-testid="stBaseButton-secondary"]:hover *,
.stDownloadButton > button[kind="secondary"]:hover *,
.stDownloadButton > button[data-testid="stBaseButton-secondary"]:hover * {
    color: var(--cad-primary) !important;
}

/* Disabled Buttons */
.stButton > button:disabled,
.stDownloadButton > button:disabled {
    background-color: #E2E8F0 !important;
    border-color: #CBD5E1 !important;
    color: #64748B !important;
    opacity: 1 !important;
}
.stButton > button:disabled *,
.stDownloadButton > button:disabled * {
    color: #64748B !important;
}

/* Form Inputs, Textareas, Selectboxes */
.stTextInput input,
.stNumberInput input,
.stTextArea textarea {
    background-color: #FFFFFF !important;
    color: var(--cad-text) !important;
    border: 1px solid var(--cad-border-strong) !important;
    border-radius: 8px !important;
    caret-color: var(--cad-primary) !important;
}
.stTextInput input:focus,
.stNumberInput input:focus,
.stTextArea textarea:focus {
    border-color: var(--cad-primary) !important;
    box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.16) !important;
}
.stTextInput input::placeholder,
.stNumberInput input::placeholder,
.stTextArea textarea::placeholder {
    color: var(--cad-muted) !important;
    opacity: 1 !important;
}

[data-testid="stMainBlockContainer"] [data-baseweb="select"] > div {
    background-color: #FFFFFF !important;
    color: var(--cad-text) !important;
    border-color: var(--cad-border-strong) !important;
    border-radius: 8px !important;
}
[data-testid="stMainBlockContainer"] [data-baseweb="select"] * {
    color: var(--cad-text) !important;
}
[data-baseweb="popover"] ul,
[data-baseweb="menu"] {
    background-color: #FFFFFF !important;
}
[data-baseweb="menu"] li,
[data-baseweb="menu"] li * {
    color: var(--cad-text) !important;
}

/* Tabs */
[data-baseweb="tab-list"] {
    gap: 8px;
    border-bottom: 1px solid var(--cad-border);
}
[data-baseweb="tab"] {
    color: var(--cad-muted) !important;
    font-weight: 600 !important;
    padding: 8px 14px !important;
}
[data-baseweb="tab"][aria-selected="true"] {
    color: var(--cad-primary) !important;
}

/* Tables / DataFrames / Images / Plotly containment */
[data-testid="stPlotlyChart"],
[data-testid="stImage"],
[data-testid="stDataFrame"] {
    max-width: 100% !important;
    overflow-x: auto !important;
}

/* Responsive Tablet Rules */
@media (max-width: 1024px) {
    [data-testid="stAppViewContainer"] [data-testid="stMainBlockContainer"] {
        padding-left: 1.25rem !important;
        padding-right: 1.25rem !important;
    }
}

/* Responsive Mobile Rules (<= 768px) */
@media (max-width: 768px) {
    [data-testid="stAppViewContainer"] [data-testid="stMainBlockContainer"] {
        padding-top: 2.75rem !important;
        padding-left: 0.75rem !important;
        padding-right: 0.75rem !important;
    }
    .cadgen-header {
        padding: 14px 16px;
        border-radius: 10px;
    }
    .cadgen-header h1 {
        font-size: 1.18rem !important;
    }
    .cadgen-header p {
        font-size: 0.82rem !important;
    }
    /* Force multi-column blocks to stack into clean single column on mobile */
    [data-testid="stHorizontalBlock"] {
        flex-direction: column !important;
        gap: 0.65rem !important;
    }
    [data-testid="stHorizontalBlock"] > [data-testid="column"],
    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        width: 100% !important;
        flex: 1 1 100% !important;
        min-width: 100% !important;
    }
    .stButton > button,
    .stDownloadButton > button {
        width: 100% !important;
    }
}
</style>
"""
