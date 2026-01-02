# Kickoff & Clicks: Measuring the Association Between Süper Lig Match Intensity and Adult Search Interest in Turkey (2020–2025)

## Overview

This project investigates whether football match intensity in Turkey's Süper Lig is associated with adult-content search interest. We combine match schedule data with Google Trends data to test for statistical associations using a reproducible data pipeline.

**Scope:** Turkey (TR), 2020-01-01 → 2025-12-31  
**League:** Süper Lig (football matches)  
**Adult-content proxy:** Google Trends interest index (keyword: `porno`, geo: `TR`)

---

## Data Sources

### Süper Lig Match Schedule

We scraped season schedule tables and extracted match timestamps, computing a binary flag for "Big Team" matches:

**Big teams list:**
- Galatasaray, Fenerbahçe, Beşiktaş, Trabzonspor

**Rule:** `big_team = 1` if any of these teams appears on either side of the match (home OR away).

### Google Trends (Turkey)

We downloaded Google Trends "interest over time" for:
- `geo = TR`
- `keyword = porno`
- time window: 2020-01 through 2025-12

Google Trends provides a normalized index (0–100) representing relative popularity over the selected window and region—not absolute search volume.

**Data granularity note:** Due to rate limiting (HTTP 429) and Google Trends behavior on long time windows, trends data is **monthly** (not daily), with timestamps at the first day of each month.

---

## Data Pipeline & Outputs

### Match-level Dataset

A CSV with fields:
- `year, month, day, time, weekday, big_team`

### Trends Dataset (Monthly)

A CSV with fields:
- `date, geo, keyword, trend`

Example:
```
2020-01-01,TR,porno,88
2020-02-01,TR,porno,89
...
```

### Monthly Match Features

We aggregated match-level data into monthly features:

- `matches_total`: number of matches in that month
- `big_matches`: count of matches where `big_team=1`
- `unique_match_days`: number of distinct calendar days containing at least one match
- `big_share`: ratio of big matches to total matches (or 0 if no matches)

### Merged Monthly Dataset (Ready for Analysis)

We merged Trends monthly data with monthly match features on `(year, month)`.

**Merged columns:**
- `year, month, geo, keyword, trend, matches_total, big_matches, unique_match_days, big_share`

Example rows:
```
2020,1,TR,porno,88,17,6,9,0.3529...
2020,2,TR,porno,89,34,15,16,0.4411...
...
```

---

## Installation & Reproduction

### Install Dependencies

```bash
pip install -U pandas requests lxml html5lib pytrends
```

### Fetch Match Schedule

```bash
python data_collection/fetch_matches.py
```

### Fetch Google Trends Data

```bash
python data_collection/fetch_porn_trends.py --geo TR --start 2020-01-01 --end 2025-12-31 --sleep 5 --tries 6
```

### Aggregate Matches to Monthly Level

```bash
python data_collection/aggregate_matches_monthly.py --in data/raw/match_times_2020_2025.csv
```

### Merge Trends and Match Features

```bash
python data_collection/merge_trends_matches_monthly.py
```

---

## Statistical Analysis

### Data Granularity

- **Match data:** Originally match-level (date/time), then aggregated to monthly features.
- **Trends data:** Monthly (from Google Trends over a multi-year window).
- **Analysis dataset:** Monthly (merged from above).

### Hypothesis Tests

Let months be indexed by $t = 1,\dots,T$. Define:

- $Y_t$: Google Trends index for month $t$ (keyword `porno`, geo TR), $Y_t \in [0,100]$
- $M_t$: total number of Süper Lig matches in month $t$
- $B_t$: number of "big team" matches in month $t$
- $S_t = \frac{B_t}{M_t}$: big-team share in month $t$ (defined as 0 if $M_t=0$)
- $\text{MoY}(t) \in \{1,\dots,12\}$: month-of-year for seasonality controls

#### Test 1: Correlation with Match Intensity

**Null hypothesis:** No linear association between Trends and match intensity.

$$H_0: \rho(Y_t, M_t)=0 \quad\text{vs}\quad H_1: \rho(Y_t, M_t)\neq 0$$

(Optionally also test Spearman rank correlation as a robustness check.)

#### Test 2: Correlation with Big-Team Intensity

$$H_0: \rho(Y_t, B_t)=0 \quad\text{vs}\quad H_1: \rho(Y_t, B_t)\neq 0$$

#### Test 3: High vs. Low Big-Team Months (Difference in Means)

Let $Q_{0.75}(B)$ be the 75th percentile of $\{B_t\}$ and $Q_{0.25}(B)$ the 25th percentile. Define groups:
- **High:** $\mathcal{H} = \{t: B_t \ge Q_{0.75}(B)\}$
- **Low:** $\mathcal{L} = \{t: B_t \le Q_{0.25}(B)\}$

Compare mean Trends:

$$H_0: \mu_{\mathcal{H}} = \mu_{\mathcal{L}} \quad\text{vs}\quad H_1: \mu_{\mathcal{H}} \ne \mu_{\mathcal{L}}$$

Use Welch's t-test (does not assume equal variances).

#### Test 4: Seasonality-Controlled Regression (Month Fixed Effects)

Model:

$$Y_t = \beta_0 + \beta_1 B_t + \beta_2 M_t + \sum_{m=2}^{12}\gamma_m \cdot \mathbf{1}\{\text{MoY}(t)=m\} + \varepsilon_t$$

Primary coefficient test:

$$H_0: \beta_1 = 0 \quad\text{vs}\quad H_1: \beta_1 \ne 0$$

**Alternative specification using big-team share:**

$$Y_t = \beta_0 + \beta_1 S_t + \beta_2 M_t + \sum_{m=2}^{12}\gamma_m \cdot \mathbf{1}\{\text{MoY}(t)=m\} + \varepsilon_t$$

Test $H_0:\beta_1=0$.

## Exploratory Data Analysis (EDA) — Summary (So Far)

We performed an EDA pass to validate data quality, understand structure, and identify statistical pitfalls before running hypothesis tests.

### Data Integrity & Coverage

- **Missing values:** None (no NaNs across all columns).
- **Duplicates:** 0 duplicate rows on the natural keys (monthly date + keyword + geo).
- **Timeline completeness:** Expected **72** months (2020-01 … 2025-12) but only **61** months are present, meaning **11 months are missing** from the merged dataset. All downstream analyses will therefore be conditional on the available months.

### Dataset Structure (Panel Data)

The merged dataset is **not** a single time series; it is a **panel**:
- Each month appears multiple times across different keywords.
- The row counts are consistent with ~**11 keywords per month** (e.g., total rows ≈ 61 months × 11 keywords).

As a result, EDA and later inference must either:
- analyze one keyword at a time (e.g., `porno`), or
- construct a monthly composite index across keywords (mean/median).

### Descriptive Statistics (Numeric Features)

Across the available monthly data:
- `trend` mean ≈ **67.6**, std ≈ **17.2**, range **2–100** (substantial variation).
- `matches_total` mean ≈ **30.4**, range **2–59**.
- `big_matches` mean ≈ **12.5**, range **1–25**.
- `unique_match_days` mean ≈ **13.0**, range **1–22**.
- `big_share` mean ≈ **0.416**, std ≈ **0.040**, range **0.333–0.538** (relatively low variance compared to counts).

### Correlation Structure (Key EDA Insight)

The match-intensity features are **highly collinear**, indicating they capture largely the same underlying monthly “football activity” signal:
- `matches_total` vs `big_matches`: **0.97**
- `matches_total` vs `unique_match_days`: **0.94**
- `big_matches` vs `unique_match_days`: **0.93**

This implies that later regression/ML models should avoid naively including all match-intensity variables together without a plan (e.g., feature selection, regularization, or a composite intensity feature).

Raw linear correlations between `trend` and match features are weak and slightly negative:
- `trend` vs `matches_total`: **-0.13**
- `trend` vs `big_matches`: **-0.14**
- `trend` vs `unique_match_days`: **-0.07**
- `trend` vs `big_share`: **-0.01**

This is an EDA observation only (no significance testing yet), suggesting that any association—if present—may be subtle, keyword-dependent, confounded by seasonality, or diluted due to monthly aggregation.

## Hypothesis Testing — Results (Monthly, Turkey)

All tests use the available **n = 61 months** (the full 2020–2025 window is 72 months; 11 months are missing due to Trends collection constraints). Because the dataset is panel-shaped (multiple keywords per month), we report results for:

- **Single-keyword baseline:** `keyword = "porno"`  
- **Composite baseline:** monthly mean `trend` across all keywords (broad NSFW interest proxy)

> Interpretation note: these are **associations**, not causal effects. Google Trends is a normalized index (0–100), not absolute volume.

### Test 1 — Correlations (Pearson + Spearman)

#### `porno` keyword (no significant associations)
Correlations between `trend` and match activity are small and not significant:

- `big_matches`: Pearson r = **-0.071** (p = 0.584), Spearman ρ = **-0.067** (p = 0.608)
- `matches_total`: Pearson r = **-0.081** (p = 0.536), Spearman ρ = **-0.083** (p = 0.526)
- `unique_match_days`: Pearson r = **0.023** (p = 0.858), Spearman ρ = **0.033** (p = 0.799)
- `big_share`: Pearson r = **0.035** (p = 0.787), Spearman ρ = **0.041** (p = 0.754)

**Conclusion:** For `porno` alone, we do not detect a statistically significant relationship with monthly football intensity.

#### Composite index (significant negative associations with match intensity)
The composite series shows moderate negative associations:

- `big_matches`: Pearson r = **-0.306** (p = **0.016**), Spearman ρ = **-0.267** (p = **0.037**)
- `matches_total`: Pearson r = **-0.283** (p = **0.027**), Spearman ρ = **-0.242** (p = 0.060)

Other features are weak/non-significant:
- `unique_match_days`: Pearson r = **-0.148** (p = 0.256)
- `big_share`: Pearson r = **-0.024** (p = 0.857)

**Conclusion:** When aggregating across keywords, higher match intensity is associated with lower composite NSFW interest (moderate effect, statistically significant for `big_matches` and Pearson for `matches_total`).

---

### Test 2 — High vs. Low Big-Team Months (Welch t-test + Effect Size)

We compare months in the bottom vs top quartile of `big_matches`:
- Q25 = **10**, Q75 = **15** (same cutoffs for both series)

#### `porno` keyword
- Low (≤10): mean trend **70.82** (n=17)
- High (≥15): mean trend **68.56** (n=18)
- Welch p = **0.547**, Cohen’s d = **-0.206** (small)

**Conclusion:** No significant difference for `porno`.

#### Composite index
- Low (≤10): mean trend **68.29** (n=17)
- High (≥15): mean trend **63.06** (n=18)
- Welch p = **0.033**, Cohen’s d = **-0.766** (moderate-to-large)

**Conclusion:** High big-team months have significantly lower composite NSFW interest than low big-team months.

---

### Test 3 — Seasonality-Controlled Regression (Month Fixed Effects)

We fit OLS models with month-of-year fixed effects `C(month)` to reduce seasonality confounding:

- A: `trend ~ big_matches + C(month)`
- B: `trend ~ matches_total + C(month)`
- C: `trend ~ big_matches + matches_total + C(month)` (interpret cautiously)

**Important modeling note:** match features are highly collinear (EDA showed `matches_total` and `big_matches` are near-duplicates), so Model C can exhibit unstable coefficients.

#### `porno` keyword
No significant coefficients:
- A (`big_matches`): p = **0.740**
- B (`matches_total`): p = **0.605**
- C: both predictors non-significant

#### Composite index
Directionally negative but not significant at 0.05:
- A (`big_matches`): coef = **-0.470**, p = **0.126**
- B (`matches_total`): p = **0.269**
- C (`big_matches`): p = **0.084** (borderline; not < 0.05)

**Conclusion:** After controlling for month-of-year, the negative association weakens and is not significant at 0.05, though it remains directionally consistent (especially for `big_matches`).

---

### Overall takeaway (so far)

- **Single keyword `porno`:** no statistically significant association with monthly match intensity across all tests.
- **Composite NSFW index:** shows statistically significant negative association in correlation tests and in the high-vs-low big-team month comparison, but evidence weakens when adding month fixed effects.

These results suggest that any detectable relationship is more visible when measuring broader NSFW interest (multiple keywords), and that seasonality/aggregation effects may meaningfully influence conclusions.
---

## Machine Learning Analysis

To complement the hypothesis testing results, we applied machine learning methods
to evaluate whether football match activity can *predict* NSFW search behavior,
rather than merely being statistically associated with it.

### Problem Formulation

Two prediction tasks were considered:

1. **Regression:** Predict the exact monthly NSFW trend value.
2. **Classification:** Predict whether a month exhibits **high** versus **low**
   NSFW interest, where “high” is defined as being above the median trend value.

The feature set included monthly match-intensity variables
(`matches_total`, `big_matches`, `unique_match_days`, `big_share`) and
lagged variables capturing temporal dependence (previous month’s NSFW trend
and match count).

### Models and Evaluation

- **Regression model:** Ridge Regression  
  Evaluated using RMSE and R².

- **Classification models:** Logistic Regression and Random Forest  
  Evaluated using Accuracy, Precision, Recall, F1-score, and confusion matrices.

Train–test splits respected time ordering (no shuffling) to avoid temporal
information leakage.

### Machine Learning Results

Regression models exhibited limited predictive performance. While prediction
error decreased after introducing lagged variables, R² values remained low or
slightly negative, indicating that football match features alone are insufficient
to precisely predict monthly NSFW trend magnitudes.

Classification models performed more robustly. Logistic Regression achieved
approximately **75% accuracy** and demonstrated strong recall for high-NSFW
months. Random Forest models did not outperform Logistic Regression, suggesting
that simpler linear decision boundaries generalize better given the dataset size
and monthly aggregation level.

### Interpretation

The machine learning findings align with the hypothesis testing results.
Football match activity appears to act as a **contextual indicator** rather than
a primary driver of NSFW search behavior. Predictive performance improves when
the task is framed as identifying periods of elevated NSFW interest instead of
predicting exact trend values, highlighting the noisy and multifactorial nature
of aggregated monthly search behavior.
