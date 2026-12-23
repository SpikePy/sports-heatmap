# Sports Heatmap

An interactive OpenStreetMap thermal heatmap for your Garmin Connect GPS activities.

![Sports Heatmap screenshot](docs/screenshot.png)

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

## Docker Usage

Pre-built images are published to Docker Hub as **`spikepy/sports-heatmap`** without any GPX files or Garmin credentials baked in. All personal data is stored in a mounted `/data` volume (`gpx/`, `.garmin_tokens/`, and `tracks.json`).

### 1. Download your Garmin GPX tracks & build the dataset

```bash
docker run -it --rm -v "$(pwd)/data:/data" spikepy/sports-heatmap sync
```

(Or run `download` and `build` separately; pass `--limit 5` to test with your 5 most recent activities.)

### 2. Start the web server (with automatic scheduled GPX sync)

```bash
docker run -d \
  --name sports-heatmap \
  -p 8000:8000 \
  -e TZ=Europe/Berlin \
  -e SYNC_CRON="0 3 * * *" \
  -v "$(pwd)/data:/data" \
  --restart unless-stopped \
  spikepy/sports-heatmap
```

Or using Docker Compose (`docker-compose.yml`):

```bash
docker compose up -d
```

Then open **http://localhost:8000** in your browser.

### Scheduled & Startup Automatic Sync (`SYNC_ON_START`, `SYNC_CRON`)

While the container is running, an integrated scheduler (`sync_scheduler.py`) automatically downloads new GPX tracks from Garmin Connect (whenever cached tokens exist in `/data/.garmin_tokens` or `GARMIN_EMAIL`/`GARMIN_PASSWORD` are set) and atomically rebuilds `/data/tracks.json`:

- **On container startup:** Runs an immediate background sync + rebuild if credentials/tokens are present (`SYNC_ON_START=1` by default; set to `0`/`off` to disable). The web server starts immediately without blocking.
- **Default schedule:** `0 3 * * *` (once daily at 03:00 in the container's `TZ` timezone).
- **Syntax:** Standard 5-field cron expression (`minute hour day-of-month month day-of-week`) or aliases like `@daily`, `@hourly`, `@weekly`.
  - Examples:
    - `0 3 * * *` — daily at 03:00
    - `0 */6 * * *` — every 6 hours
    - `30 20 * * 0` — every Sunday at 20:30
    - `off` or `""` — disable automatic sync

### Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `SYNC_ON_START` | `1` | Run a background Garmin GPX sync & rebuild on container startup if credentials/tokens exist (`0` / `off` to disable) |
| `SYNC_PRUNE` | `1` | Remove local `.gpx` files that were deleted on Garmin Connect after a complete listing (`0` / `off` to keep deleted tracks) |
| `SYNC_CRON` | `0 3 * * *` | Cron expression for automatic Garmin GPX sync & dataset rebuild (`off` / `""` to disable) |
| `TZ` | `UTC` | Timezone used for `SYNC_CRON` schedules and log timestamps (e.g. `Europe/Berlin`) |
| `AUTO_BUILD` | `1` | Build `/data/tracks.json` on startup if missing and `/data/gpx` contains `.gpx` files |
| `DATA_DIR` | `/data` | Directory inside the container for `gpx/`, `.garmin_tokens/`, and `tracks.json` |
| `PORT` | `8000` | HTTP port inside the container |
| `HOST` | `0.0.0.0` | Bind address inside the container |

### Automatic Docker Hub Builds (GitHub Actions)

Pushes to `main` and `v*` tags automatically build and push multi-arch images (`linux/amd64`, `linux/arm64`) via [.github/workflows/docker-publish.yml](.github/workflows/docker-publish.yml). Configure these repository secrets in GitHub:
- `DOCKERHUB_USERNAME` (e.g. `spikepy`)
- `DOCKERHUB_TOKEN` (Docker Hub Personal Access Token)

## Local Setup (without Docker)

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

Personal GPS files (`gpx/`, `data/`), generated track coordinates (`site/data/tracks.json`), and Garmin session tokens (`.garmin_tokens/`) are excluded via `.gitignore` and `.dockerignore` and are never committed to Git or baked into Docker images.
