#!/usr/bin/env python3
"""
fetch_porn_trends.py — Google Trends interest_over_time for 2020-01-01..2025-12-31

Output (default):
  data/raw/nsfw_trends_daily_2020_2025.csv

This version is BUILT FOR REALITY:
  - Some keywords return empty data -> we SKIP them (unless --strict)
  - We avoid pytrends urllib3 Retry (method_whitelist crash)
  - We do manual retries + backoff
  - We pace requests to reduce blocking
  - We offer stitched daily mode for "every day" long ranges

Important:
  - Trends values are normalized (0–100), not absolute volume.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import date, timedelta
from io import StringIO
from typing import List, Optional, Tuple

import pandas as pd
from pytrends.request import TrendReq


DEFAULT_KWS = [
    "porno",
    "porn",
    "erotik",
    "xxx",
    "18+",
    "porno izle",
    "porn izle",
    "erotik izle",
    "yetişkin",
    "onlyfans",
    "nsfw",
]

# If you insist on adding extra candidates, do it via --kws, not by editing code every time.


def _clean(x: object) -> str:
    if x is None:
        return ""
    s = str(x).replace("\xa0", " ").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _is_daily_granularity(df: pd.DataFrame) -> bool:
    if df.empty:
        return False
    dates = pd.to_datetime(df["date"]).sort_values().unique()
    if len(dates) < 10:
        return False
    deltas = pd.Series(dates[1:] - dates[:-1]).dt.days
    return float(deltas.median()) == 1.0


@dataclass
class StitchCfg:
    chunk_days: int = 120
    overlap_days: int = 21
    sleep_s: float = 1.5
    tries: int = 6


def _make_windows(start: date, end: date, chunk_days: int, overlap_days: int) -> List[Tuple[date, date]]:
    if chunk_days <= overlap_days + 1:
        raise ValueError("chunk_days must be > overlap_days + 1")

    windows: List[Tuple[date, date]] = []
    cur = start
    while cur <= end:
        w_end = min(cur + timedelta(days=chunk_days - 1), end)
        windows.append((cur, w_end))
        if w_end == end:
            break
        cur = w_end - timedelta(days=overlap_days - 1)
    return windows


def _rescale_new_chunk(prev: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    merged = prev.merge(new, on="date", how="inner", suffixes=("_prev", "_new"))
    merged = merged.dropna()
    merged = merged[merged["trend_new"] != 0]
    if merged.empty:
        return new.copy()

    ratios = (merged["trend_prev"] / merged["trend_new"]).dropna()
    if ratios.empty:
        return new.copy()

    scale = float(ratios.median())
    out = new.copy()
    out["trend"] = out["trend"] * scale
    return out


def _fetch_once(pytrends: TrendReq, kw: str, geo: str, timeframe: str) -> pd.DataFrame:
    """
    One request to pytrends.
    Can return empty. That's not exceptional; the keyword may simply have no usable data.
    """
    pytrends.build_payload([kw], timeframe=timeframe, geo=geo)
    df = pytrends.interest_over_time()
    if df is None or df.empty:
        return pd.DataFrame()

    df = df.reset_index().rename(columns={kw: "trend"})
    if "isPartial" in df.columns:
        df = df.drop(columns=["isPartial"])
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df["keyword"] = kw
    df["geo"] = geo
    return df[["date", "geo", "keyword", "trend"]]


def _fetch_with_retries(
    pytrends: TrendReq,
    kw: str,
    geo: str,
    timeframe: str,
    tries: int,
    sleep_s: float,
    strict: bool,
) -> Optional[pd.DataFrame]:
    """
    Retry wrapper that:
      - retries on exceptions
      - treats empty dataframe as "no data" (not a fatal crash unless strict)
    """
    last_err: Optional[Exception] = None
    for attempt in range(1, tries + 1):
        try:
            df = _fetch_once(pytrends, kw, geo, timeframe)
            if df.empty:
                # Keyword has no data for this window/geo. Not worth retrying endlessly.
                msg = f"[SKIP] kw='{kw}' returned empty dataframe for timeframe='{timeframe}'"
                if strict:
                    raise RuntimeError(msg)
                print(msg, file=sys.stderr)
                return None
            return df
        except Exception as e:
            last_err = e
            wait = min(60.0, (2 ** (attempt - 1)) * sleep_s)
            print(f"[WARN] kw='{kw}' attempt {attempt}/{tries} failed: {e}", file=sys.stderr)
            time.sleep(wait)

    if strict:
        raise RuntimeError(f"Failed kw='{kw}' after {tries} tries. Last error: {last_err}")

    print(f"[SKIP] kw='{kw}' failed after {tries} tries. Last error: {last_err}", file=sys.stderr)
    return None


def _fetch_daily_stitched(
    pytrends: TrendReq,
    kw: str,
    geo: str,
    start: date,
    end: date,
    cfg: StitchCfg,
    strict: bool,
) -> Optional[pd.DataFrame]:
    """
    Stitched daily series for a long range.
    If keyword yields empty in ANY chunk, we skip that chunk. If too many chunks are empty,
    the keyword gets skipped entirely (unless strict).
    """
    windows = _make_windows(start, end, cfg.chunk_days, cfg.overlap_days)

    stitched: Optional[pd.DataFrame] = None
    good_chunks = 0

    for i, (w_start, w_end) in enumerate(windows, 1):
        timeframe = f"{w_start.isoformat()} {w_end.isoformat()}"
        print(f"[GET] window {i}/{len(windows)} kw='{kw}' {timeframe}")

        df = _fetch_with_retries(
            pytrends=pytrends,
            kw=kw,
            geo=geo,
            timeframe=timeframe,
            tries=cfg.tries,
            sleep_s=cfg.sleep_s,
            strict=False,  # chunk-level strict makes no sense; keyword-level strict handled below
        )
        time.sleep(cfg.sleep_s)

        if df is None or df.empty:
            continue

        if not _is_daily_granularity(df):
            # If it isn't daily, our stitching assumptions break. Skip keyword (or crash if strict).
            msg = f"[SKIP] kw='{kw}' got non-daily granularity in chunk {timeframe}. Try smaller --chunk-days."
            if strict:
                raise RuntimeError(msg)
            print(msg, file=sys.stderr)
            return None

        good_chunks += 1

        # Keep only date+trend for scaling work
        chunk = df[["date", "trend"]].copy()

        if stitched is None:
            stitched = chunk
        else:
            chunk_scaled = _rescale_new_chunk(stitched, chunk)
            existing = set(stitched["date"])
            tail = chunk_scaled[~chunk_scaled["date"].isin(existing)]
            stitched = pd.concat([stitched, tail], ignore_index=True)

    if stitched is None or good_chunks < 2:
        msg = f"[SKIP] kw='{kw}' insufficient usable chunks to stitch daily series."
        if strict:
            raise RuntimeError(msg)
        print(msg, file=sys.stderr)
        return None

    stitched = stitched.sort_values("date").drop_duplicates(subset=["date"], keep="first").reset_index(drop=True)

    # Reindex to every day
    full_dates = pd.date_range(start, end, freq="D").date
    full = pd.DataFrame({"date": full_dates}).merge(stitched, on="date", how="left")
    full["geo"] = geo
    full["keyword"] = kw

    return full[["date", "geo", "keyword", "trend"]]


def main() -> None:
    ap = argparse.ArgumentParser(description="Fetch Google Trends interest_over_time for keywords and date range.")
    ap.add_argument("--geo", default="TR")
    ap.add_argument("--start", default="2020-01-01")
    ap.add_argument("--end", default="2025-12-31")
    ap.add_argument("--kws", nargs="+", default=DEFAULT_KWS)
    ap.add_argument("--out", default="data/raw/nsfw_trends_daily_2020_2025.csv")
    ap.add_argument("--hl", default="tr-TR")
    ap.add_argument("--tz", type=int, default=180)

    ap.add_argument("--stitch-daily", action="store_true", help="Force daily via stitched windows.")
    ap.add_argument("--chunk-days", type=int, default=120, help="Window size; smaller => more likely daily.")
    ap.add_argument("--overlap-days", type=int, default=21)
    ap.add_argument("--sleep", type=float, default=1.5)
    ap.add_argument("--tries", type=int, default=6)
    ap.add_argument("--strict", action="store_true", help="Fail hard if any keyword fails (default: skip failures).")
    ap.add_argument("--fill", action="store_true", help="Interpolate missing trend values per keyword (optional).")
    args = ap.parse_args()

    start_d = pd.to_datetime(args.start).date()
    end_d = pd.to_datetime(args.end).date()
    if start_d > end_d:
        raise SystemExit("[ERROR] start date is after end date.")

    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    # IMPORTANT: no retries/backoff here (that triggered your crash)
    pytrends = TrendReq(hl=args.hl, tz=args.tz)

    parts: List[pd.DataFrame] = []

    if args.stitch_daily:
        cfg = StitchCfg(
            chunk_days=args.chunk_days,
            overlap_days=args.overlap_days,
            sleep_s=args.sleep,
            tries=args.tries,
        )
        for kw in args.kws:
            series = _fetch_daily_stitched(pytrends, kw, args.geo, start_d, end_d, cfg, strict=args.strict)
            if series is not None and not series.empty:
                parts.append(series)
            time.sleep(args.sleep)
    else:
        timeframe = f"{args.start} {args.end}"
        for kw in args.kws:
            print(f"[GET] kw='{kw}' geo={args.geo} timeframe='{timeframe}'")
            df = _fetch_with_retries(
                pytrends=pytrends,
                kw=kw,
                geo=args.geo,
                timeframe=timeframe,
                tries=args.tries,
                sleep_s=args.sleep,
                strict=args.strict,
            )
            if df is not None and not df.empty:
                parts.append(df)
            time.sleep(args.sleep)

    if not parts:
        raise SystemExit("[ERROR] No keyword returned any data. Try fewer keywords or a different seed (e.g., 'porno').")

    out = pd.concat(parts, ignore_index=True)

    # Enforce range
    out["date"] = pd.to_datetime(out["date"]).dt.date
    out = out[(out["date"] >= start_d) & (out["date"] <= end_d)].copy()

    # If stitch_daily, ensure full grid per keyword
    if args.stitch_daily:
        full_dates = pd.date_range(start_d, end_d, freq="D").date
        full_grid = pd.MultiIndex.from_product([full_dates, [args.geo], sorted(out["keyword"].unique())],
                                               names=["date", "geo", "keyword"]).to_frame(index=False)
        out = full_grid.merge(out, on=["date", "geo", "keyword"], how="left")

        if args.fill:
            out["trend"] = pd.to_numeric(out["trend"], errors="coerce")
            out = out.sort_values(["keyword", "date"], kind="stable")
            out["trend"] = out.groupby("keyword")["trend"].transform(lambda s: s.interpolate(limit_direction="both"))

    out.to_csv(args.out, index=False)
    print(f"[DONE] wrote {len(out)} rows -> {args.out}")

    missing = int(out["trend"].isna().sum())
    if missing:
        print(
            f"[WARN] {missing} missing trend values (gaps/blocks/low volume). "
            f"Use --fill if you need no NaNs, and document it.",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
