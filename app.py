from io import StringIO
import os

import leafmap.foliumap as leafmap
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

# 1. Page Configuration
st.set_page_config(
    page_title="HydroDash — FLEX-Topo & Live Telemetry",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- Custom CSS: Midnight Obsidian & Indigo/Violet Theme ---
st.markdown("""
<style>
    /* Canvas & Padding */
    .stApp {
        background-color: #0D0D12;
    }
    .block-container {
        padding-top: 1.2rem;
        padding-bottom: 1.5rem;
    }

    /* Sidebar Styling */
    section[data-testid="stSidebar"] {
        background-color: #12121A;
        border-right: 1px solid #262636;
    }

    /* Floating KPI Cards */
    div[data-testid="stMetric"] {
        background-color: #16161F;
        border: 1px solid #262636;
        border-radius: 12px;
        padding: 16px 20px;
        box-shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
    }
    div[data-testid="stMetricLabel"] {
        color: #9CA3AF !important;
        font-size: 0.85rem !important;
        font-weight: 500 !important;
    }
    div[data-testid="stMetricValue"] {
        color: #FFFFFF !important;
        font-size: 1.85rem !important;
        font-weight: 700 !important;
    }

    /* Bordered Card Containers */
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #16161F;
        border: 1px solid #262636 !important;
        border-radius: 12px !important;
    }

    /* Modern Pill Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
        border-bottom: 1px solid #262636;
        padding-bottom: 8px;
    }
    .stTabs [data-baseweb="tab"] {
        background-color: #16161F;
        border: 1px solid #262636;
        border-radius: 8px;
        padding: 6px 18px;
        color: #9CA3AF;
        font-size: 0.9rem;
    }
    .stTabs [aria-selected="true"] {
        background: linear-gradient(135deg, #4F46E5 0%, #7C3AED 100%) !important;
        border-color: #6366F1 !important;
        color: #FFFFFF !important;
        font-weight: 600;
    }

    /* Top Nav Header Bar */
    .top-nav-bar {
        display: flex;
        justify-content: space-between;
        align-items: center;
        background-color: #16161F;
        border: 1px solid #262636;
        border-radius: 12px;
        padding: 14px 22px;
        margin-bottom: 16px;
    }
    .brand-title {
        font-size: 1.25rem;
        font-weight: 700;
        color: #FFFFFF;
        letter-spacing: -0.02em;
    }
    .brand-accent {
        color: #818CF8;
    }
    .brand-sub {
        font-size: 0.85rem;
        color: #9CA3AF;
        margin-left: 12px;
        padding-left: 12px;
        border-left: 1px solid #2E2E42;
    }
    .status-pill {
        background-color: rgba(99, 102, 241, 0.15);
        color: #A5B4FC;
        border: 1px solid rgba(99, 102, 241, 0.35);
        padding: 5px 12px;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 600;
    }
</style>
""", unsafe_allow_html=True)


# --- Live Telemetry Scraper (Public InfoBanjir AJAX Endpoint) ---
@st.cache_data(ttl=900)
def fetch_all_jps_selangor(state_code="SEL"):
    url = (
        "https://publicinfobanjir.water.gov.my/aras-air/data-paras-air/"
        f"aras-air-data/?state={state_code}&district=ALL&station=ALL"
    )
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Referer": f"https://publicinfobanjir.water.gov.my/aras-air/data-paras-air/?state={state_code}",
        "Accept-Language": "en-US,en;q=0.9,ms;q=0.8",
    }
    try:
        r = requests.get(url, headers=headers, timeout=20)
        r.raise_for_status()
        tables = pd.read_html(StringIO(r.text))
    except Exception as e:
        return pd.DataFrame(), f"Could not fetch data from Public InfoBanjir: {e}"

    if not tables:
        return pd.DataFrame(), "No station table found in response."

    # Pick the largest table on the page (the main telemetry table)
    df = max(tables, key=len).copy()

    # Flatten MultiIndex headers (the portal uses merged "Tahap Nilai Ambang" headers)
    if isinstance(df.columns, pd.MultiIndex):
        new_cols = []
        for col in df.columns:
            joined = " ".join(
                str(x).strip() for x in col if "unnamed" not in str(x).lower()
            )
            new_cols.append(joined)
        df.columns = new_cols
    else:
        df.columns = [str(c).strip() for c in df.columns]

    # Auto-map Malay/English headers to dashboard schema
    col_map = {}
    used_targets = set()
    for c in df.columns:
        cl = c.lower()
        target = None
        if "id stesen" in cl or "station id" in cl:
            target = "Station Id"
        elif "nama stesen" in cl or "station name" in cl:
            target = "Station Name"
        elif "daerah" in cl or "district" in cl:
            target = "District"
        elif "sub lembangan" in cl or "sub basin" in cl:
            target = "Sub Basin"
        elif "lembangan" in cl or "basin" in cl:
            target = "Basin"
        elif "kemaskini" in cl or "last update" in cl:
            target = "Last Updated"
        elif "aras air" in cl or "water level" in cl:
            target = "Water Level (m)"
        elif "normal" in cl:
            target = "Normal"
        elif "waspada" in cl or "alert" in cl:
            target = "Alert"
        elif "amaran" in cl or "warning" in cl:
            target = "Warning"
        elif "bahaya" in cl or "danger" in cl:
            target = "Danger"

        if target and target not in used_targets:
            col_map[c] = target
            used_targets.add(target)

    df = df.rename(columns=col_map)
    df = df.loc[:, ~df.columns.duplicated()]

    # Drop any repeated header or empty rows
    if "Station Name" in df.columns:
        df = df.dropna(subset=["Station Name"])
        df = df[
            ~df["Station Name"]
            .astype(str)
            .str.lower()
            .str.contains("nama stesen|tiada data", na=False)
        ]

    # Clean numeric columns
    for col in ["Water Level (m)", "Normal", "Alert", "Warning", "Danger"]:
        if col in df.columns:
            df[col] = df[col].astype(str).str.replace(r"[^\d.\-]", "", regex=True)
            df[col] = pd.to_numeric(df[col], errors="coerce")

    if "Water Level (m)" in df.columns:
        df.loc[df["Water Level (m)"] <= -900, "Water Level (m)"] = pd.NA

    return df.reset_index(drop=True), None


def get_status(row):
    wl = row.get("Water Level (m)")
    danger = row.get("Danger")
    warning = row.get("Warning")
    alert = row.get("Alert")
    if pd.isna(wl):
        return "No Data"
    elif pd.notna(danger) and wl >= danger:
        return "Danger"
    elif pd.notna(warning) and wl >= warning:
        return "Warning"
    elif pd.notna(alert) and wl >= alert:
        return "Alert"
    else:
        return "Normal"


def highlight_status(val):
    colors = {
        "Normal": "background-color: rgba(56, 189, 248, 0.18); color: #7DD3FC; font-weight: 600;",
        "Alert": "background-color: rgba(168, 85, 247, 0.22); color: #D8B4FE; font-weight: 600;",
        "Warning": "background-color: rgba(249, 115, 22, 0.22); color: #FDBA74; font-weight: 600;",
        "Danger": "background-color: rgba(239, 68, 68, 0.25); color: #FCA5A5; font-weight: 600;",
        "No Data": "background-color: rgba(156, 163, 175, 0.12); color: #9CA3AF;",
    }
    return colors.get(val, "")


# 2. Sleek Top Navigation Bar
st.markdown("""
<div class="top-nav-bar">
    <div>
        <span class="brand-title">hydro<span class="brand-accent">dash</span></span>
        <span class="brand-sub">Selangor &amp; Langat River Basins &nbsp;•&nbsp; FLEX-Topo Framework</span>
    </div>
    <div>
        <span class="status-pill">● JPS Live Telemetry</span>
    </div>
</div>
""", unsafe_allow_html=True)

# 3. Sidebar Controls
st.sidebar.markdown("### Filters & Controls")

df_all, error_msg = fetch_all_jps_selangor("SEL")

if not df_all.empty and "District" in df_all.columns:
    district_list = ["All Districts"] + sorted(df_all["District"].dropna().unique().tolist())
    selected_district = st.sidebar.selectbox("District", district_list)
    if selected_district == "All Districts":
        df_wl = df_all.copy()
    else:
        df_wl = df_all[df_all["District"] == selected_district].copy()
else:
    df_wl = pd.DataFrame()
    selected_district = "None"

if not df_wl.empty and "Water Level (m)" in df_wl.columns:
    df_wl["Status"] = df_wl.apply(get_status, axis=1)
else:
    df_wl["Status"] = "No Data"

status_filter = st.sidebar.multiselect(
    "Flood Status",
    options=["Normal", "Alert", "Warning", "Danger", "No Data"],
    default=["Normal", "Alert", "Warning", "Danger"]
)
hide_offline = st.sidebar.toggle("Hide Offline (-9999) Sensors", value=True)

df_filtered = df_wl[df_wl["Status"].isin(status_filter)].copy()
if hide_offline and "Water Level (m)" in df_filtered.columns:
    df_filtered = df_filtered.dropna(subset=["Water Level (m)"])

station_row = None
if not df_filtered.empty and "Station Name" in df_filtered.columns:
    selected_station = st.sidebar.selectbox(
        "Active Station",
        df_filtered["Station Name"].astype(str).tolist()
    )
    station_row = df_filtered[df_filtered["Station Name"].astype(str) == selected_station].iloc[0]

st.sidebar.divider()
st.sidebar.markdown("### Map Layers")
basemap_choice = st.sidebar.selectbox(
    "Basemap",
    ["CartoDB.DarkMatter", "Google Hybrid", "Google Terrain", "Google Satellite", "OpenStreetMap"]
)
active_raster = st.sidebar.radio(
    "GIS Raster Overlay",
    ["None", "LULC Map (Pending .tif)", "DEM & HAND (Pending .tif)", "FLEX-Topo HRUs (Pending .tif)"]
)
raster_opacity = st.sidebar.slider("Overlay Opacity", min_value=0.0, max_value=1.0, value=0.65, step=0.05)

if not df_all.empty:
    csv_data = df_all.to_csv(index=False).encode("utf-8")
    st.sidebar.download_button(
        label="Export Station Data (CSV)",
        data=csv_data,
        file_name="jps_selangor_stations.csv",
        mime="text/csv"
    )

# 4. Top KPI Cards
kpi1, kpi2, kpi3, kpi4 = st.columns(4)
if station_row is not None:
    wl_val = station_row.get("Water Level (m)")
    warn_val = station_row.get("Warning")
    dang_val = station_row.get("Danger")
    kpi1.metric(
        "Water Level",
        f"{wl_val:.2f} m" if pd.notna(wl_val) else "—",
        str(station_row.get("Status", "Live"))
    )
    kpi2.metric("Warning Level", f"{warn_val:.2f} m" if pd.notna(warn_val) else "—")
    kpi3.metric("Danger Level", f"{dang_val:.2f} m" if pd.notna(dang_val) else "—")
    kpi4.metric("Active Stations", f"{len(df_filtered)}", f"{selected_district}")
else:
    kpi1.metric("Water Level", "Offline", "Check Filters")
    kpi2.metric("Warning Level", "—")
    kpi3.metric("Danger Level", "—")
    kpi4.metric("Model Engine", "FLEX-Topo")
    if error_msg:
        st.error(f"Could not fetch live data: {error_msg}")

st.write("")

# 5. Tabbed Workspace
tab_live, tab_rating, tab_flex = st.tabs([
    "Overview",
    "Rating Curve",
    "FLEX-Topo Evaluation"
])

# --- TAB 1: Overview (Map + Gauge + Table) ---
with tab_live:
    col_left, col_right = st.columns([1.85, 1.15])

    with col_left:
        with st.container(border=True):
            st.markdown("##### Basin Spatial View (WGS 84)")
            m = leafmap.Map(center=[3.120, 101.750], zoom=10)

            if basemap_choice == "Google Hybrid":
                m.add_basemap("HYBRID")
            elif basemap_choice == "Google Terrain":
                m.add_basemap("TERRAIN")
            elif basemap_choice == "Google Satellite":
                m.add_basemap("SATELLITE")
            else:
                m.add_basemap(basemap_choice)

            raster_files = {
                "LULC Map (Pending .tif)": "data/lulc_selangor.tif",
                "DEM & HAND (Pending .tif)": "data/dem_hand_selangor.tif",
                "FLEX-Topo HRUs (Pending .tif)": "data/flextopo_hru.tif"
            }
            selected_file = raster_files.get(active_raster)
            if selected_file and os.path.exists(selected_file):
                m.add_raster(selected_file, opacity=raster_opacity, layer_name=active_raster)

            m.to_streamlit(height=430)

    with col_right:
        with st.container(border=True):
            st.markdown("##### Threshold Status Gauge")
            if station_row is not None and pd.notna(station_row.get("Water Level (m)")):
                wl = float(station_row["Water Level (m)"])
                alert = float(station_row["Alert"]) if pd.notna(station_row.get("Alert")) else max(0.5, wl * 0.8)
                warn = float(station_row["Warning"]) if pd.notna(station_row.get("Warning")) else alert + 1.0
                dang = float(station_row["Danger"]) if pd.notna(station_row.get("Danger")) else warn + 1.0
                max_axis = max(dang * 1.2, wl + 1.0)

                fig_gauge = go.Figure(go.Indicator(
                    mode="gauge+number",
                    value=wl,
                    title={"text": f"{station_row['Station Name']}", "font": {"color": "#E5E7EB", "size": 14}},
                    number={"font": {"color": "#FFFFFF", "size": 32}, "suffix": " m"},
                    gauge={
                        "axis": {"range": [0, max_axis], "tickcolor": "#6B7280", "tickfont": {"color": "#9CA3AF"}},
                        "bar": {"color": "#818CF8", "thickness": 0.25},
                        "bgcolor": "#0D0D12",
                        "borderwidth": 1,
                        "bordercolor": "#262636",
                        "steps": [
                            {"range": [0, alert], "color": "rgba(56, 189, 248, 0.35)"},
                            {"range": [alert, warn], "color": "rgba(129, 140, 248, 0.4)"},
                            {"range": [warn, dang], "color": "rgba(249, 115, 22, 0.45)"},
                            {"range": [dang, max_axis], "color": "rgba(239, 68, 68, 0.55)"},
                        ],
                        "threshold": {"line": {"color": "#FFFFFF", "width": 3}, "thickness": 0.8, "value": dang},
                    },
                ))
                fig_gauge.update_layout(
                    height=265,
                    margin=dict(l=20, r=20, t=45, b=10),
                    paper_bgcolor="rgba(0,0,0,0)",
                    font=dict(color="#F3F4F6")
                )
                st.plotly_chart(fig_gauge, use_container_width=True)
            else:
                st.info("Select an active station with a valid water level reading.")

        with st.container(border=True):
            st.markdown("##### Layer Status")
            if active_raster != "None":
                st.caption(f"Overlay: **{active_raster}** (Opacity: `{raster_opacity:.2f}`)")
                st.caption("Place exported `.tif` inside `data/` to activate.")
            else:
                st.caption(f"Basemap: **{basemap_choice}** active.")

    with st.container(border=True):
        st.markdown(f"##### Station Telemetry Breakdown — {selected_district}")
        st.caption(f"Displaying **{len(df_filtered)}** of **{len(df_wl)}** stations matching active filters.")
        if not df_filtered.empty:
            styled_df = df_filtered.style.map(highlight_status, subset=["Status"])
            st.dataframe(styled_df, use_container_width=True, hide_index=True)

# --- TAB 2: Rating Curve Simulator ---
with tab_rating:
    with st.container(border=True):
        st.markdown("##### Stage-Discharge Rating Curve Simulator")
        st.latex(r"Q = c \cdot \max(0, H - H_0)^n")

        col_ctrl, col_plot = st.columns([1, 2])
        with col_ctrl:
            c_val = st.number_input("Coefficient (c)", value=15.0, step=0.5)
            h0_val = st.number_input("Zero-Flow Datum (H₀, m)", value=0.5, step=0.1)
            n_val = st.slider("Exponent (n)", min_value=1.0, max_value=3.0, value=1.8, step=0.05)

            current_h = (
                float(station_row["Water Level (m)"])
                if (station_row is not None and pd.notna(station_row.get("Water Level (m)")))
                else 2.5
            )
            est_q = c_val * (max(0.0, current_h - h0_val) ** n_val)
            st.metric("Estimated Discharge (Q)", f"{est_q:.2f} m³/s", f"H = {current_h:.2f} m")

        with col_plot:
            h_range = np.linspace(h0_val, max(h0_val + 8.0, current_h + 2.0), 100)
            q_range = c_val * ((h_range - h0_val) ** n_val)

            fig_rc = go.Figure()
            fig_rc.add_trace(go.Scatter(
                x=h_range, y=q_range, mode="lines",
                line=dict(color="#818CF8", width=3),
                fill="tozeroy", fillcolor="rgba(99, 102, 241, 0.12)",
                name="Rating Curve"
            ))
            fig_rc.add_trace(go.Scatter(
                x=[current_h], y=[est_q], mode="markers",
                marker=dict(size=12, color="#F97316", line=dict(color="#FFFFFF", width=2)),
                name="Live JPS Reading"
            ))
            fig_rc.update_layout(
                xaxis_title="Water Level, H (m)",
                yaxis_title="Discharge, Q (m³/s)",
                height=340,
                margin=dict(l=10, r=10, t=20, b=10),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="#0D0D12",
                font=dict(color="#E5E7EB"),
                xaxis=dict(gridcolor="#262636"),
                yaxis=dict(gridcolor="#262636")
            )
            st.plotly_chart(fig_rc, use_container_width=True)

# --- TAB 3: FLEX-Topo Evaluation ---
with tab_flex:
    with st.container(border=True):
        st.markdown("##### FLEX-Topo Landscape & Hydrograph Evaluation")
        st.caption("Upload observed vs. simulated discharge CSV files from your FLEX-Topo calibration runs to review NSE, KGE, R², and RMSE.")

        uploaded_csv = st.file_uploader("Upload FLEX-Topo CSV Output", type=["csv"])
        if uploaded_csv is not None:
            df_eval = pd.read_csv(uploaded_csv)
            st.dataframe(df_eval.head(20), use_container_width=True, hide_index=True)
        else:
            st.info("Upload a FLEX-Topo simulation CSV (e.g., Date, Q_obs, Q_sim) to plot hydrographs and compute metrics.")