"""Forecast calculations shared by charts, tables and exports."""
import numpy as np
import pandas as pd

START = "Start (UTC)"
END = "End (UTC)"
ISSUED = "Issued (UTC)"
ALTITUDE = "Altitude (ft)"
SPEED = "Speed (kt)"
DIRECTION = "Direction (°)"
TEMP = "Temperature (°C)"
GROUP = ["Station", ALTITUDE]
WINDOW = [START, END]
COLUMNS = GROUP + WINDOW + [ISSUED, SPEED, DIRECTION, TEMP]
FIRST = "First issue (UTC)"
LAST = "Latest issue (UTC)"
HISTORY = GROUP + WINDOW + [FIRST, LAST, "Initial", "Latest"]
HEAD = "Headwind (kt)"
CROSS = "Crosswind (kt)"
SECTORS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
           "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
BANDS = ["0–<10", "10–<20", "20–<30", "30–<50", "≥50"]


def shared_windows(data, usable, group_count):
    counts = data.loc[usable].groupby(WINDOW).size()
    common = counts[counts == group_count].index
    return data.loc[pd.MultiIndex.from_frame(data[WINDOW]).isin(common)]


def coverage(data, usable, stations, levels):
    groups = pd.MultiIndex.from_product([stations, levels], names=GROUP)
    valid = data.loc[usable].groupby(GROUP)[START]
    result = valid.agg(["count", "min", "max"]).reindex(groups)
    result.columns = ["Usable", "First start (UTC)", "Last start (UTC)"]
    result["Usable"] = result["Usable"].fillna(0).astype(int)
    total = data[GROUP[:1] + WINDOW].drop_duplicates().groupby("Station").size()
    result["Missing"] = result.index.get_level_values("Station").map(total).fillna(0).astype(int) - result["Usable"]
    return result.reset_index()


def thresholds(data, metric, limit, above):
    values = data[metric]
    matches = values.ge(limit) if above else values.le(limit)
    counts = data.assign(Matches=matches).groupby(GROUP).agg(
        Matches=("Matches", "sum"), Readings=(metric, "count"))
    counts["Percent"] = 100 * counts["Matches"] / counts["Readings"]
    return counts.reset_index(), data.loc[matches]


def components(data, course):
    angle = np.deg2rad(data[DIRECTION] - course)
    result = data.copy()
    result[HEAD] = (data[SPEED] * np.cos(angle)).round(9)
    result[CROSS] = (data[SPEED] * np.sin(angle)).round(9)
    result.loc[data[SPEED].eq(0), [HEAD, CROSS]] = 0
    return result


def wind_rose(data):
    valid = data.loc[data[SPEED].gt(0) & data[DIRECTION].notna()]
    sectors = ((valid[DIRECTION] + 11.25) % 360 // 22.5).astype(int)
    bands = pd.cut(valid[SPEED], [0, 10, 20, 30, 50, np.inf], labels=BANDS, right=False)
    counts = pd.crosstab(sectors, bands).reindex(index=range(16), columns=BANDS, fill_value=0)
    counts.index = SECTORS
    return counts


def revisions(history):
    results = []
    for station, level, start, end, first, last, before, after in history.itertuples(index=False, name=None):
        if first == last:
            status = "Single issue"
        elif before is None:
            status = "Added"
        elif after is None:
            status = "Removed"
        else:
            status = "Unchanged" if before == after else "Changed"
        row = dict(zip(GROUP + WINDOW + [FIRST, LAST], [station, level, start, end, first, last]))
        row["Status"] = status
        row["First lead (h)"] = (start - first).total_seconds() / 3600
        row["Latest lead (h)"] = (start - last).total_seconds() / 3600
        for index, metric in enumerate([SPEED, DIRECTION, TEMP]):
            old = before[index] if before else None
            new = after[index] if after else None
            delta = new - old if old is not None and new is not None and first != last else None
            if metric == DIRECTION and delta is not None:
                delta = (delta + 180) % 360 - 180
            row["First " + metric] = old
            row["Latest " + metric] = new
            row["Change " + metric] = delta
        results.append(row)
    return pd.DataFrame(results)


def intervals(data):
    """Split overlapping validity intervals at their boundaries, newest issue wins."""
    for level, group in data.groupby(ALTITUDE):
        events = sorted(set(group[START]) | set(group[END]))
        records = iter(group.sort_values(START).to_dict("records"))
        next_row = next(records, None)
        active = []
        for left, right in zip(events, events[1:]):
            while next_row and next_row[START] <= left:
                active.append(next_row)
                next_row = next(records, None)
            active = [row for row in active if row[END] > left]
            if active:
                row = max(active, key=lambda item: (item[ISSUED], item[START]))
                yield left, right, row
