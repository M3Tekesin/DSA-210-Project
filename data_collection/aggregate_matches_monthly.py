#!/usr/bin/env python3
import argparse
import os
import pandas as pd

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default="data/raw/match_times_2020_2025.csv",
                    help="Input matches CSV with year,month,day,time,weekday,big_team")
    ap.add_argument("--out", default="data/processed/match_features_monthly.csv",
                    help="Output monthly features CSV")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    df = pd.read_csv(args.inp)
    # build date
    df["date"] = pd.to_datetime(dict(year=df["year"], month=df["month"], day=df["day"]), errors="coerce")
    df = df.dropna(subset=["date"]).copy()

    # monthly aggregates
    g = df.groupby([df["date"].dt.year.rename("year"), df["date"].dt.month.rename("month")])

    out = g.agg(
        matches_total=("date", "size"),
        big_matches=("big_team", "sum"),
        unique_match_days=("date", lambda s: s.dt.date.nunique()),
    ).reset_index()

    # helpful derived feature
    out["big_share"] = (out["big_matches"] / out["matches_total"]).fillna(0.0)

    out.to_csv(args.out, index=False)
    print(f"[DONE] wrote {len(out)} rows -> {args.out}")

if __name__ == "__main__":
    main()
