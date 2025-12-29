# Apple Music to ListenBrainz Importer

![AI Slop](https://img.shields.io/badge/vibe_coded-claude_sonnet_4.5-orange?style=flat&logo=claude&label=vibe%20coded)

Import your Apple Music listening history into ListenBrainz.

## Features

- 97% artist coverage with automatic metadata enrichment
- Filters based on ListenBrainz criteria (50% played or 4 minutes minimum)
- Automatic retry on network errors
- Rich progress display
- Automatic deduplication

## Installation

```bash
cd apple-music-scrobble-importer
uv sync
```

## Usage

### Get Your Data

1. Request your Apple data from https://privacy.apple.com/
2. Download the export (takes several days)
3. Extract and locate the directory: `Apple Media Services Information Part 1 of 2/Apple_Media_Services/Apple Music Activity/`

### Get Your ListenBrainz Token

1. Go to https://listenbrainz.org/settings/
2. Copy your user token

### Analyze Data

```bash
uv run python -m apple_music_listenbrainz_importer.cli analyze \
  "/path/to/Apple Music Activity/Apple Music Play Activity.csv"
```

### Import

```bash
uv run python -m apple_music_listenbrainz_importer.cli import-csv \
  "/path/to/Apple Music Activity/Apple Music Play Activity.csv" \
  --token YOUR_TOKEN \
  --yes
```

## How It Works

### 1. Auto-Discovery
The tool automatically finds enrichment files in the same directory:
- `Apple Music Library Tracks.json` (tracks you've saved to library)
- `Apple Music - Track Play History.csv` (all tracks you've played)

### 2. Metadata Enrichment
Apple Music Play Activity CSV lacks artist names. The tool enriches data by matching track titles with:
- Library JSON: Reliable metadata for saved tracks
- Track Play History CSV: Artist info for all played tracks

Result: 97% artist coverage

### 3. Filtering
Only genuine listens are submitted:
- Played 50% of track OR
- Played 4+ minutes

Typical filtering: 38,000 records → 9,300 listens (24%)

### 4. Submission
- Batches of 100 listens
- 1 second rate limiting
- Automatic retry on network errors (3 attempts with exponential backoff)
- Tagged as `listening_from: apple_music`

### 5. Deduplication
ListenBrainz deduplicates by (username, timestamp, track_name). Safe to re-run.

## Options

```
--token, -t       ListenBrainz user token (or set LISTENBRAINZ_TOKEN env var)
--yes, -y         Skip confirmation prompt
--dry-run, -d     Parse without submitting
--no-filter       Don't filter listens
--min-percentage  Minimum play percentage (default: 0.5)
--min-duration    Minimum play duration in seconds (default: 240)
```

## License

MIT
