# Sports Heatmap

An interactive OpenStreetMap thermal heatmap for your Garmin Connect GPS activities.

## Features

- **Garmin Connect Bulk GPX Downloader** (`download_gpx.py`)
  - Downloads all GPS-tracked activities directly as `.gpx` files.
  - Supports MFA and caches session tokens locally (`.garmin_tokens/`) so you only log in once.
  - Incremental sync: skips already-downloaded files and indoor/non-GPS activities, with automatic rate-limit retry.
- **Fast GPX Preprocessor** (`build_data.py`)
  - Simplifies raw GPX tracks using Douglas-Peucker (~12 m tolerance) and computes Haversine distances into a compact `site/data/tracks.json`.
- **Interactive OpenStreetMap Heatmap** (`site/`)
  - **Thermal Heatmap**: Seldom-visited sections glow cool blue/cyan, while frequently visited sections heat up through green and yellow to fiery orange, red, and white-hot.
  - **Activity & Date Filters**: Filter by sport (Biking, Running, Hiking, Walking, Mountaineering, Inline Skating, Swimming, Other) and year range.
  - **Click-to-Inspect**: Click any section on the map to see a chronological list of every visit and track that passed through that spot, and click any track to highlight its full route.
  - **Multiple Base Maps**: Switch between Dark (CSS-filtered OpenStreetMap, no API key required), OSM Standard, OpenTopoMap, and Google Maps (Streets, Satellite Hybrid, Terrain).

## Setup

### 1. Create a virtual environment & install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Download your Garmin GPX tracks

Test with your 5 most recent activities first (prompts for your Garmin email, password, and MFA code):

```bash
.venv/bin/python download_gpx.py --limit 5
```

Download all activities:

```bash
.venv/bin/python download_gpx.py
```

### 3. Build the heatmap dataset

```bash
.venv/bin/python build_data.py
```

### 4. Launch the website locally

```bash
python3 serve.py
```

This serves `site/` at **http://127.0.0.1:8000** and automatically opens a new tab in your default browser (use `--port` to change the port or `--no-browser` to skip opening the browser).

## Updating with New Activities

Whenever you record new activities on Garmin:

```bash
.venv/bin/python download_gpx.py
.venv/bin/python build_data.py
```

Then reload the page.

## Privacy

Personal GPS files (`gpx/`), generated track coordinates (`site/data/tracks.json`), and Garmin session tokens (`.garmin_tokens/`) are excluded via `.gitignore` and are never committed to Git.
