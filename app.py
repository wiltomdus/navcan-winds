import os
from datetime import UTC, datetime, timedelta
from time import monotonic

import pandas as pd
import plotly.express as px
import streamlit as st
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from forecasts import normalize, summarize

START = "Start (UTC)"
END = "End (UTC)"
ISSUED = "Issued (UTC)"
ALTITUDE = "Altitude (ft)"
SPEED = "Speed (kt)"
DIRECTION = "Direction (°)"
TEMP = "Temperature (°C)"
COLUMNS = ["Station", ALTITUDE, START, END, ISSUED, SPEED, DIRECTION, TEMP]


@st.cache_data(ttl=300, show_spinner=False)
def load_station(station):
    with MongoClient(os.environ["NAVCAN_MONGO_URI"], timeoutMS=10000) as client:
        documents = client[station].upper_winds.find({}, {"RAW.data.data.text": 1})
        rows, skipped = normalize(station, documents)
    return rows, skipped, datetime.now(UTC)


def date_range(data):
    first = data[START].min().date()
    last = data[START].max().date()
    st.caption(f"Forecast starts in UTC · {first} to {last}")
    choices = ["7 days", "30 days", "90 days", "1 year", "All", "Custom"]
    choice = st.radio("Date range", choices, index=1, horizontal=True)
    if choice == "All":
        return first, last
    today = datetime.now(UTC).date()
    if choice == "Custom":
        dates = st.date_input("Start and end dates (UTC)", (first, last),
                              min_value=first, max_value=last)
        if len(dates) != 2:
            st.info("Select an end date.")
            st.stop()
        return dates
    if choice == "1 year":
        return (pd.Timestamp(today) - pd.DateOffset(years=1)).date() + timedelta(days=1), today
    return today - timedelta(days=int(choice.split()[0]) - 1), today


def main():
    st.set_page_config(page_title="NAVCAN Upper Winds", layout="wide")
    st.title("NAVCAN Upper Winds")
    stations = list(dict.fromkeys(code.strip().upper()
                                  for code in os.environ["NAVCAN_ICAO_CODES"].split(",")
                                  if code.strip()))
    if not stations:
        st.error("No stations configured.")
        return
    with st.sidebar:
        selected = st.multiselect("Stations", stations,
                                  default=["CYYU" if "CYYU" in stations else stations[0]])
        metric = st.radio("Metric", [SPEED, DIRECTION, TEMP])
        if st.button("Refresh"):
            load_station.clear()
    if not selected:
        st.info("Select a station.")
        return

    rows, failed, refreshed = [], [], []
    skipped = 0
    with st.spinner("Reading forecasts"):
        for station in selected:
            try:
                records, invalid, timestamp = load_station(station)
            except PyMongoError:
                failed.append(station)
                continue
            if not records:
                failed.append(station)
            rows.extend(records)
            refreshed.append(timestamp)
            skipped += invalid
    if failed:
        st.warning("Incomplete results. No forecasts available for " + ", ".join(failed))
        if st.button("Retry"):
            load_station.clear()
            st.rerun()
    if skipped:
        st.warning(f"Skipped {skipped} malformed forecast entries.")
    if not rows:
        return
    st.sidebar.caption(f"Last refresh · {min(refreshed):%Y-%m-%d %H:%M:%S} UTC")
    data = pd.DataFrame(rows, columns=COLUMNS)
    levels = sorted(data[ALTITUDE].unique().tolist())
    altitudes = st.sidebar.multiselect("Altitude (ft)", levels,
                                       default=[3000 if 3000 in levels else levels[0]])
    first, last = date_range(data)
    mask = (data[START].dt.date.between(first, last) & data[ALTITUDE].isin(altitudes))
    filtered = data.loc[mask].sort_values([START, "Station", ALTITUDE])
    if filtered.empty:
        st.info("No forecasts match these filters.")
        return

    plot = filtered.assign(Series=filtered["Station"] + " · " +
                           filtered[ALTITUDE].astype(str) + " ft")
    chart = px.line(plot, x=START, y=metric, color="Series", markers=True,
                    hover_data=[END, ISSUED])
    if metric == DIRECTION:
        chart.update_traces(mode="markers")
        chart.update_yaxes(range=[0, 360], dtick=45)
    if filtered[metric].isna().all():
        st.info("No measurements for this metric in the selected forecasts.")
    else:
        st.plotly_chart(chart, width="stretch")

    stats = []
    for (station, level), group in filtered.groupby(["Station", ALTITUDE]):
        values = group[metric].dropna().tolist()
        stats.append({"Station": station, ALTITUDE: level,
                      **summarize(values, metric == DIRECTION)})
    st.subheader("Statistics")
    st.caption("Latest bulletin per validity window · Equal weight per forecast · Missing values excluded")
    st.dataframe(pd.DataFrame(stats).round(3), hide_index=True)
    st.subheader("Forecasts")
    st.dataframe(filtered, hide_index=True)
    st.download_button("Download CSV", filtered.to_csv(index=False),
                       "navcan-winds.csv", "text/csv")


if __name__ == "__main__":
    main()
