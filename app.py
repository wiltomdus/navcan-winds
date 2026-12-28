import os
from datetime import UTC, datetime, timedelta
import plotly.graph_objects as go

import pandas as pd
import plotly.express as px
import streamlit as st
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from forecasts import normalize, summarize

import analytics as a
from analytics import (ALTITUDE, COLUMNS, CROSS, DIRECTION, END, GROUP, HEAD,
                       HISTORY, ISSUED, SPEED, START, TEMP)

TOOLS = ["Trends", "Thresholds", "Time–altitude heatmap", "Wind rose",
         "Wind components", "Forecast revisions"]

@st.cache_data(ttl=300, show_spinner=False)
def load_station(station):
    with MongoClient(os.environ["NAVCAN_MONGO_URI"], timeoutMS=10000) as client:
        documents = client[station].upper_winds.find({}, {"RAW.data.data.text": 1})
        rows, skipped, history = normalize(station, documents, revisions=True)
    return rows, skipped, history, datetime.now(UTC)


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
        tool = st.selectbox("Analysis", TOOLS)
        if st.button("Refresh"):
            load_station.clear()
    if not selected:
        st.info("Select a station.")
        return

    rows, history, failed, refreshed = [], [], [], []
    skipped = 0
    with st.spinner("Reading forecasts"):
        for station in selected:
            try:
                records, invalid, issues, timestamp = load_station(station)
            except PyMongoError:
                failed.append(station)
                continue
            if not records:
                failed.append(station)
            rows.extend(records)
            history.extend(issues)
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
    revisions = pd.DataFrame(history, columns=HISTORY)
    levels = sorted(revisions[ALTITUDE].unique().tolist())
    altitudes = st.sidebar.multiselect("Altitude (ft)", levels,
                                       default=[3000 if 3000 in levels else levels[0]])
    first, last = date_range(data)
    if not altitudes:
        st.info("Select an altitude.")
        return
    shared = st.sidebar.checkbox("Shared windows only")
    if shared and failed:
        st.info("A station is unavailable. Clear Shared windows only to use available forecasts.")
        return
    if tool == "Wind rose":
        altitudes = [st.selectbox("Wind rose altitude (ft)", altitudes)]
    if tool in TOOLS[:3]:
        metrics = [SPEED, DIRECTION, TEMP] if tool == "Trends" else [SPEED, TEMP]
        metric = st.sidebar.radio("Metric", metrics, key=tool)
    else:
        metric = DIRECTION

    source = revisions if tool == "Forecast revisions" else data
    period = source.loc[source[START].dt.date.between(first, last)]
    filtered = period.loc[period[ALTITUDE].isin(altitudes)].sort_values([START, *GROUP])
    if tool == "Forecast revisions":
        usable = filtered[a.FIRST].ne(filtered[a.LAST])
    elif tool in ("Wind rose", "Wind components"):
        usable = filtered[SPEED].gt(0) & filtered[DIRECTION].notna()
        if tool == "Wind components":
            usable |= filtered[SPEED].eq(0)
    else:
        usable = filtered[metric].notna()
    if shared:
        filtered = a.shared_windows(filtered, usable, len(selected) * len(altitudes))
        period = filtered
    if filtered.empty:
        st.info("No shared windows. Clear Shared windows only to expand the results."
                if shared else "No forecasts match these filters.")
        return

    st.subheader("Coverage")
    st.caption("Missing includes absent levels and unusable readings. For revisions, usable means two distinct issues.")
    coverage = a.coverage(period, usable.reindex(period.index, fill_value=False), selected, altitudes)
    st.dataframe(coverage, hide_index=True)
    if tool == "Thresholds":
        result = threshold_view(filtered, metric, coverage[GROUP])
    elif tool == "Trends":
        result = trends(filtered, metric)
    elif tool == "Time–altitude heatmap":
        result = heatmap(filtered, metric, altitudes)
    elif tool == "Wind rose":
        result = rose_view(filtered)
    elif tool == "Wind components":
        result = component_view(filtered)
    else:
        result = revision_view(filtered)
        filtered = data.merge(filtered[GROUP + a.WINDOW], on=GROUP + a.WINDOW)
    st.download_button("Download analysis CSV", result.to_csv(index=False),
                       tool.lower().replace(" ", "-") + ".csv", "text/csv")
    st.subheader("Forecasts")
    st.dataframe(filtered, hide_index=True)
    st.download_button("Download CSV", filtered.to_csv(index=False),
                       "navcan-winds.csv", "text/csv")


def trends(filtered, metric):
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
    return pd.DataFrame(stats)


def threshold_view(data, metric, groups):
    limit = st.number_input(metric + " threshold", value=50.0 if metric == SPEED else 0.0)
    comparison = st.radio("Comparison", ["At or above", "At or below"],
                          index=int(metric == TEMP), horizontal=True)
    summary, matches = a.thresholds(data, metric, limit, comparison == "At or above")
    summary = groups.merge(summary, how="left", on=GROUP)
    summary[["Matches", "Readings"]] = summary[["Matches", "Readings"]].fillna(0).astype(int)
    st.dataframe(summary.round(2), hide_index=True)
    st.subheader("Matching forecasts")
    st.dataframe(matches, hide_index=True)
    return summary.assign(Metric=metric, Threshold=limit, Comparison=comparison).merge(
        matches, on=GROUP, how="left")


def heatmap(data, metric, levels):
    low, high = data[metric].min(), data[metric].max()
    if pd.isna(low):
        st.info("No readings for this metric.")
        return data
    if low == high:
        low, high = low - 1, high + 1
    for station, group in data.groupby("Station"):
        figure = go.Figure()
        cells = {}
        for left, right, row in a.intervals(group):
            cells.setdefault(row[ALTITUDE], []).append((left, right, row))
        for level, intervals in cells.items():
            edges = [intervals[0][0]]
            values, details = [], []
            for left, right, row in intervals:
                if edges[-1] != left:
                    edges.append(left)
                    values.append(None)
                    details.append("")
                edges.append(right)
                values.append(row[metric])
                details.append(f"{level} ft<br>{row[START]} to {row[END]}<br>Issued {row[ISSUED]}")
            index = levels.index(level)
            figure.add_trace(go.Heatmap(
                x=edges, y=[index - 0.5, index + 0.5], z=[values], text=[details],
                coloraxis="coloraxis", hoverongaps=False,
                hovertemplate="%{text}<br>" + metric + " %{z}<extra></extra>"))
        figure.update_layout(title=station, xaxis_title="Validity (UTC)",
                             coloraxis=dict(cmin=low, cmax=high, colorscale="Viridis",
                                            colorbar=dict(title=metric)))
        figure.update_yaxes(tickvals=list(range(len(levels))), ticktext=levels,
                            range=[-0.5, len(levels) - 0.5], title=ALTITUDE)
        st.plotly_chart(figure, width="stretch")
    return data


def rose_view(data):
    results = []
    for station, group in data.groupby("Station"):
        counts = a.wind_rose(group)
        total = counts.to_numpy().sum()
        calm = group[SPEED].eq(0).sum()
        missing = (group[SPEED].gt(0) & group[DIRECTION].isna()).sum()

        percentages = counts * 100 / total if total else counts
        table = counts.rename_axis("Sector").reset_index().melt(
            id_vars="Sector", var_name="Band (kt)", value_name="Count")
        table["Percent"] = percentages.to_numpy().T.flatten()
        results.append(table.assign(Station=station, Calm=calm, MissingHeadings=missing,
                                    **{ALTITUDE: group[ALTITUDE].iloc[0]}))
    maximum = max(table.groupby("Sector")["Percent"].sum().max() for table in results)
    for table in results:
        station = table["Station"].iloc[0]
        total = table["Count"].sum()
        calm = table["Calm"].iloc[0]
        missing = table["MissingHeadings"].iloc[0]
        st.subheader(station)
        st.caption(f"{total} directional readings · {calm} calm · {missing} missing headings")
        if total:
            figure = px.bar_polar(table, r="Percent", theta="Sector", color="Band (kt)",
                                  category_orders={"Sector": a.SECTORS})
            figure.update_layout(polar=dict(radialaxis=dict(range=[0, maximum], ticksuffix="%")))
            st.plotly_chart(figure, width="stretch")
    st.caption("Percent of non-calm winds with a known direction.")
    return pd.concat(results, ignore_index=True)


def component_view(data):
    course = st.number_input("Course (° true)", min_value=0, max_value=359, value=0)
    result = a.components(data, course)
    st.caption("Positive values indicate headwind or wind from the right. Negative values indicate tailwind or wind from the left.")
    chart = px.line(result, x=START, y=[HEAD, CROSS], color="Station", line_dash=ALTITUDE,
                    markers=True, hover_data=[END, ISSUED])
    st.plotly_chart(chart, width="stretch")
    summary = result.assign(Magnitude=result[CROSS].abs()).groupby(GROUP).agg(
        Median_headwind=(HEAD, "median"), Median_crosswind=("Magnitude", "median"),
        P90_crosswind=("Magnitude", lambda values: values.quantile(0.9)))
    st.caption("Median signed headwind and median and 90th percentile crosswind magnitude in knots")
    st.dataframe(summary.round(2))
    return result.assign(Course=course).merge(summary.reset_index(), on=GROUP)


def revision_view(history):
    result = a.revisions(history)
    counts = result.groupby(GROUP + ["Status"]).size().unstack(fill_value=0)
    st.dataframe(counts)
    single = result["Status"].eq("Single issue")
    st.caption(f"{result.loc[single, ['Station', *a.WINDOW]].drop_duplicates().shape[0]} station windows have only one issue.")
    st.dataframe(result.loc[~single], hide_index=True)
    with st.expander("Single-issue forecasts"):
        st.dataframe(result.loc[single], hide_index=True)
    return result


if __name__ == "__main__":
    main()
