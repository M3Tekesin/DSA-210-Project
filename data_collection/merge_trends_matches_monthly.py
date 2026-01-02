#!/usr/bin/env python3
import argparse
import os
import pandas as pd

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trends", default="data/raw/nsfw_trends_daily_2020_2025.csv",
                    help="Trends CSV with date,geo,keyword,trend (your file is monthly)")
    ap.add_argument("--features", default="data/processed/match_features_monthly.csv",
                    help="Monthly match features CSV")
    ap.add_argument("--out", default="data/processed/merged_monthly.csv",
                    help="Merged output CSV")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    tr = pd.read_csv(args.trends)
    tr["date"] = pd.to_datetime(tr["date"], errors="coerce")
    tr = tr.dropna(subset=["date"]).copy()
    tr["year"] = tr["date"].dt.year.astype(int)
    tr["month"] = tr["date"].dt.month.astype(int)

    # If multiple keywords later, you can keep keyword column; for now you have 'porno'
    tr = tr[["year", "month", "geo", "keyword", "trend"]]

    feat = pd.read_csv(args.features)

    merged = tr.merge(feat, on=["year", "month"], how="inner")

    merged.to_csv(args.out, index=False)
    print(f"[DONE] wrote {len(merged)} rows -> {args.out}")

if __name__ == "__main__":
    main()
