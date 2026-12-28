"""Normalize NAV CANADA bulletins before applying any analysis filters."""
import json
import math
from datetime import UTC, datetime
from statistics import fmean, median, pvariance


def timestamp(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("Expected a time zone")
    return instant.astimezone(UTC)


def parse(text):
    bulletin = json.loads(text)
    issued, start, end = map(timestamp, bulletin[2:3] + bulletin[5:7])
    if start >= end or not isinstance(bulletin[-1], list) or not bulletin[-1]:
        raise ValueError("Invalid forecast window or rows")
    levels = {}
    for row in bulletin[-1]:
        altitude, heading, speed, temperature = row[:4]
        if type(altitude) is not int or altitude in levels:
            raise ValueError("Invalid altitude")
        if any(value is not None and type(value) is not int
               for value in (heading, speed, temperature)):
            raise ValueError("Invalid measurement")
        if speed == 0:
            heading = None
        levels[altitude] = (speed, heading, temperature)
    return issued, start, end, levels


def normalize(station, documents):
    latest = {}
    skipped = 0
    for document in documents:
        try:
            entries = document["RAW"]["data"][0]["data"]
            if not isinstance(entries, list) or not entries:
                raise ValueError("Missing bulletins")
        except (KeyError, TypeError, IndexError, ValueError):
            skipped += 1
            continue
        for position, entry in enumerate(entries):
            try:
                issued, start, end, levels = parse(entry["text"])
            except (KeyError, TypeError, IndexError, ValueError, OverflowError):
                skipped += 1
                continue
            window = (start, end)
            rank = (issued, document["_id"], position)
            if window not in latest or rank > latest[window][0]:
                latest[window] = (rank, levels)

    rows = []
    for (start, end), (rank, levels) in sorted(latest.items()):
        for altitude, measurements in sorted(levels.items()):
            rows.append((station, altitude, start, end, rank[0], *measurements))
    return rows, skipped


def summarize(values, direction=False):
    count = len(values)
    if not count:
        return {"Count": 0}
    if direction:
        angles = [math.radians(value) for value in values]
        x = fmean(map(math.cos, angles))
        y = fmean(map(math.sin, angles))
        length = math.hypot(x, y)
        mean = math.degrees(math.atan2(y, x)) % 360 if length > 1e-12 else None
        if mean is not None and math.isclose(mean, 360, abs_tol=1e-12, rel_tol=0):
            mean = 0.0
        return {"Count": count, "Circular mean (°)": mean,
                "Circular variance": max(0, 1 - length)}
    variance = pvariance(values)
    return {"Count": count, "Mean": fmean(values), "Variance": variance,
            "Std. dev.": math.sqrt(variance), "Median": median(values),
            "Min": min(values), "Max": max(values)}
