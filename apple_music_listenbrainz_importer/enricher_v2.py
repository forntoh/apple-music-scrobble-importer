"""enhanced enricher using both library json and track play history csv."""

import json
from pathlib import Path
from typing import Dict

import pandas as pd
from rich.console import Console

console = Console()


class EnhancedLibraryEnricher:
    """enriches play activity with artist info from multiple sources."""

    def __init__(
        self,
        library_json_path: str | Path | None = None,
        track_history_csv_path: str | Path | None = None,
    ):
        """initialize enricher with multiple data sources.

        args:
            library_json_path: path to apple music library tracks json
            track_history_csv_path: path to track play history csv
        """
        self.library_path = Path(library_json_path) if library_json_path else None
        self.track_history_path = Path(track_history_csv_path) if track_history_csv_path else None

        # lookup table: track_name (lowercase) -> {artist, album, title}
        self.lookup: Dict[str, dict] = {}

        self._load_sources()

    def _load_sources(self):
        """load and index all available data sources."""
        sources_loaded = []

        # source 1: library json (more reliable metadata)
        if self.library_path and self.library_path.exists():
            try:
                with open(self.library_path, 'r') as f:
                    library_data = json.load(f)

                for track in library_data:
                    title = track.get('Title', '').strip()
                    if title:
                        key = title.lower()
                        self.lookup[key] = {
                            'artist': track.get('Artist', 'Unknown Artist'),
                            'album': track.get('Album'),
                            'title': title,
                            'source': 'library'
                        }

                sources_loaded.append(f"library json ({len(library_data)} tracks)")
            except Exception as e:
                console.print(f"[yellow]warning: failed to load library json: {e}[/yellow]")

        # source 2: track play history csv (broader coverage)
        if self.track_history_path and self.track_history_path.exists():
            try:
                df = pd.read_csv(self.track_history_path)

                added_count = 0
                for _, row in df.iterrows():
                    track_name = row.get('Track Name')
                    if pd.isna(track_name):
                        continue

                    # parse "Artist - Track" format
                    parts = str(track_name).split(" - ", 1)
                    if len(parts) == 2:
                        artist = parts[0].strip()
                        track = parts[1].strip()

                        if track:
                            key = track.lower()
                            # only add if not already in lookup (library takes precedence)
                            if key not in self.lookup:
                                self.lookup[key] = {
                                    'artist': artist,
                                    'album': None,
                                    'title': track,
                                    'source': 'play_history'
                                }
                                added_count += 1

                sources_loaded.append(f"track play history ({added_count} new tracks)")
            except Exception as e:
                console.print(f"[yellow]warning: failed to load track play history: {e}[/yellow]")

        # report what was loaded
        if sources_loaded:
            console.print(f"[green]loaded data from: {', '.join(sources_loaded)}[/green]")
            console.print(f"[green]total indexed tracks: {len(self.lookup):,}[/green]")
        else:
            console.print("[yellow]warning: no data sources loaded[/yellow]")

    def enrich_row(self, row: pd.Series) -> pd.Series:
        """enrich a play activity row with artist info.

        args:
            row: pandas series representing a play activity record

        returns:
            enriched row with Artist_Name and Track_Name
        """
        song_name = row.get('Song Name', '')

        if pd.isna(song_name):
            song_name = ''

        # look up by track name
        key = str(song_name).lower().strip()

        if key in self.lookup:
            track_info = self.lookup[key]
            row['Artist_Name'] = track_info['artist']
            row['Track_Name'] = track_info['title']
            if track_info['album']:
                row['Album_Name'] = track_info['album']
            row['Metadata_Source'] = track_info['source']
        else:
            # fallback: unknown artist
            row['Artist_Name'] = 'Unknown Artist'
            row['Track_Name'] = song_name if song_name else 'Unknown Track'
            row['Metadata_Source'] = 'none'

        return row

    def enrich_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        """enrich entire dataframe with artist info.

        args:
            df: dataframe of play activity records

        returns:
            enriched dataframe with Artist_Name and Track_Name columns
        """
        console.print("[cyan]enriching with metadata from multiple sources...[/cyan]")

        enriched = df.apply(self.enrich_row, axis=1)

        # count matches by source
        known_artists = (enriched['Artist_Name'] != 'Unknown Artist').sum()
        from_library = (enriched.get('Metadata_Source', '') == 'library').sum()
        from_history = (enriched.get('Metadata_Source', '') == 'play_history').sum()

        console.print(f"[green]found artist info for {known_artists:,}/{len(df):,} tracks[/green]")
        console.print(f"  - from library: {from_library:,}")
        console.print(f"  - from play history: {from_history:,}")
        console.print(f"  - unknown: {len(df) - known_artists:,}")

        return enriched
