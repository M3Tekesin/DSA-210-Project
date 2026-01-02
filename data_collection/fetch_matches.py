#!/usr/bin/env python3
"""
fetch_matches.py — Build ONE CSV of match timestamps only (year,month,day,time,weekday)
Range: 2020-01-01 .. 2025-12-21 (inclusive)

No teams in the output. No venues. No nonsense.
But we DO use team names internally to compute:
  - big_team: 1 if any of {Galatasaray, Fenerbahçe, Beşiktaş, Trabzonspor} is on either side.

Data source:
  FBref season schedule pages (Scores & Fixtures) for Süper Lig (comp id 26).

Why multiple seasons?
  Because Jan 2020 sits inside the 2019-2020 season, and Dec 2025 sits inside 2025-2026.

Philosophy:
  - One request per season page. Minimal traffic. Minimal drama.
  - Parse only what we need.
  - Fail loudly if the layout changes, because silent wrong data is worse than a crash.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from io import StringIO
from typing import Optional, Tuple, List

import pandas as pd
import requests


COMP_ID = 26  # FBref Süper Lig competition id
BASE = "https://fbref.com"
DEFAULT_OUT = "data/raw/match_times_2020_2025.csv"

# The "Big 4" (Turkish football edition).
# We'll normalize names so "Fenerbahçe" matches "fenerbahce", etc.
BIG_TEAMS = {"galatasaray", "fenerbahce", "besiktas", "trabzonspor"}


def clean(x: object) -> str:
    """Basic string cleanup: strip + normalize whitespace. Web tables are messy by nature."""
    if x is None:
        return ""
    s = str(x).replace("\xa0", " ").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def parse_date(date_str: object) -> Optional[pd.Timestamp]:
    """Parse date -> date-only Timestamp. If it fails, return None."""
    s = clean(date_str)
    if not s:
        return None
    try:
        dt = pd.to_datetime(s, errors="raise")
        return pd.Timestamp(dt.date())
    except Exception:
        return None


def parse_time(time_str: object) -> Optional[str]:
    """
    Extract HH:MM from whatever FBref provides.
    If missing/TBD -> None.
    """
    s = clean(time_str)
    if not s:
        return None
    m = re.search(r"(\d{1,2}):(\d{2})", s)
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return f"{hh:02d}:{mm:02d}"
    return None


def norm_team_name(x: object) -> str:
    """
    Normalize team name aggressively so the big-team check is robust:
      - lowercase
      - Turkish chars -> ascii-ish
      - punctuation -> spaces
      - collapse whitespace

    We are not writing a linguistic thesis here. We just want matching that doesn't suck.
    """
    s = clean(x).lower()

    # Normalize Turkish letters
    trans = str.maketrans({
        "ç": "c", "ğ": "g", "ı": "i", "İ": "i",
        "ö": "o", "ş": "s", "ü": "u",
    })
    s = s.translate(trans)

    # Drop punctuation (A.Ş., FC, etc. become irrelevant noise)
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def is_big_team(home: object, away: object) -> int:
    """
    Return 1 if either side contains one of the big teams.
    Substring match is intentional: handles 'Galatasaray A.Ş.' and sponsor prefixes.
    """
    h = norm_team_name(home)
    a = norm_team_name(away)
    for t in BIG_TEAMS:
        if t in h or t in a:
            return 1
    return 0


def season_schedule_url(season: str) -> str:
    """
    FBref schedule URL pattern:
      /en/comps/<id>/<season>/schedule/<season>-Super-Lig-Scores-and-Fixtures

    This is the same general pattern used across many FBref competitions.
    """
    return f"{BASE}/en/comps/{COMP_ID}/{season}/schedule/{season}-Super-Lig-Scores-and-Fixtures"


def fetch_html(url: str, timeout: Tuple[int, int] = (10, 60), retries: int = 4) -> str:
    """
    Fetch HTML with retries + backoff.
    The internet is a chaotic wasteland. Act accordingly.
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; DSA210-match-times/1.0)",
        "Accept-Language": "en-US,en;q=0.9,tr;q=0.8",
    }
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
            r.raise_for_status()
            return r.text
        except Exception as e:
            last_err = e
            wait = 2 ** (attempt - 1)
            print(f"[WARN] fetch failed {attempt}/{retries}: {e}", file=sys.stderr)
            time.sleep(wait)

    raise RuntimeError(f"Failed to fetch {url}. Last error: {last_err}")


def pick_schedule_table(html: str) -> pd.DataFrame:
    """
    FBref pages can contain multiple tables.
    We pick the one that looks like a schedule: has Date, Time, Home, Away, and is large-ish.

    If FBref changes layout, we crash loudly. Silent failure = garbage data = bad grade.
    """
    tables = pd.read_html(StringIO(html))
    if not tables:
        raise RuntimeError("No tables found on the page.")

    best = None
    best_score = -1

    for t in tables:
        cols = [str(c).strip().lower() for c in t.columns]
        score = 0
        if "date" in cols:
            score += 4
        if "time" in cols:
            score += 4
        if "home" in cols:
            score += 3
        if "away" in cols:
            score += 3
        if "wk" in cols:
            score += 1
        if len(t) >= 50:
            score += 1
        if score > best_score:
            best_score = score
            best = t

    if best is None or best_score < 10:
        raise RuntimeError("Could not identify the schedule table (layout may have changed).")

    return best


def extract_times_and_bigteam(df: pd.DataFrame) -> pd.DataFrame:
    """
    Extract:
      - year, month, day, time, weekday
      - big_team (computed from Home/Away)
    """
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    for c in df.columns:
        df[c] = df[c].map(clean)

    # Find needed columns case-insensitively
    def find_col(wanted: str) -> str:
        for c in df.columns:
            if c.lower() == wanted.lower():
                return c
        raise KeyError(f"Missing '{wanted}' column. Found: {list(df.columns)}")

    date_c = find_col("Date")
    time_c = find_col("Time")
    home_c = find_col("Home")
    away_c = find_col("Away")

    dates = df[date_c].map(parse_date)
    times = df[time_c].map(parse_time).fillna("")

    out = pd.DataFrame({
        "date": dates,
        "time": times,
        "home": df[home_c],
        "away": df[away_c],
    }).dropna(subset=["date"])

    # Timestamp fields
    out["year"] = out["date"].dt.year.astype(int)
    out["month"] = out["date"].dt.month.astype(int)
    out["day"] = out["date"].dt.day.astype(int)
    out["weekday"] = out["date"].dt.strftime("%a")

    # Big team flag (computed internally, teams not output)
    out["big_team"] = out.apply(lambda r: is_big_team(r["home"], r["away"]), axis=1)

    return out[["year", "month", "day", "time", "weekday", "big_team"]]


def season_list(first: str, last: str) -> List[str]:
    """Generate seasons like 2019-2020, 2020-2021, ..., inclusive."""
    def start_year(s: str) -> int:
        return int(s.split("-")[0])

    a = start_year(first)
    b = start_year(last)
    return [f"{y}-{y+1}" for y in range(a, b + 1)]


def main() -> None:
    ap = argparse.ArgumentParser(description="Fetch Süper Lig match timestamps into one CSV (with big_team flag).")
    ap.add_argument("--start-date", default="2020-01-01", help="inclusive, YYYY-MM-DD")
    ap.add_argument("--end-date", default="2025-12-21", help="inclusive, YYYY-MM-DD")
    ap.add_argument("--first-season", default="2019-2020", help="FBref season label")
    ap.add_argument("--last-season", default="2025-2026", help="FBref season label")
    ap.add_argument("--out", default=DEFAULT_OUT, help="Output CSV path")
    ap.add_argument("--sleep", type=float, default=0.8, help="politeness delay between season requests")
    args = ap.parse_args()

    start = pd.to_datetime(args.start_date).date()
    end = pd.to_datetime(args.end_date).date()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    all_parts: List[pd.DataFrame] = []
    seasons = season_list(args.first_season, args.last_season)

    print(f"[INFO] pulling seasons: {seasons}")
    for s in seasons:
        url = season_schedule_url(s)
        print(f"[GET] {s} -> {url}")

        html = fetch_html(url)
        table = pick_schedule_table(html)
        part = extract_times_and_bigteam(table)

        all_parts.append(part)
        time.sleep(args.sleep)

    out = pd.concat(all_parts, ignore_index=True)

    # Filter to requested range (inclusive)
    dt = pd.to_datetime(dict(year=out["year"], month=out["month"], day=out["day"])).dt.date
    mask = (dt >= start) & (dt <= end)
    out = out.loc[mask].copy()

    # De-duplicate and sort (stable ordering for sanity + grading)
    out = (
        out.drop_duplicates()
           .sort_values(["year", "month", "day", "time"], kind="stable")
           .reset_index(drop=True)
    )

    out.to_csv(args.out, index=False)
    print(f"[DONE] wrote {len(out)} rows -> {args.out}")


if __name__ == "__main__":
    main()
