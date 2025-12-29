"""enricher for adding artist metadata from apple music library."""

import json
from pathlib import Path
from typing import Dict, Tuple

import pandas as pd
from rich.console import Console

console = Console()


class LibraryEnricher:
    """enriches play activity data with artist info from library json."""

    def __init__(self, library_json_path: str | Path):
        """initialize enricher with library json path.

        args:
            library_json_path: path to apple music library tracks json
        """
        self.library_path = Path(library_json_path)
        self.lookup: Dict[Tuple[str, str], dict] = {}
        self._load_library()

    def _load_library(self):
        """load and index the library json."""
        if not self.library_path.exists():
            console.print(f"[yellow]warning: library json not found: {self.library_path}[/yellow]")
            return

        try:
            with open(self.library_path, 'r') as f:
                library_data = json.load(f)

            console.print(f"[cyan]loading library with {len(library_data)} tracks...[/cyan]")

            # create lookup by (title, album) -> track info
            for track in library_data:
                title = track.get('Title', '').lower().strip()
                album = track.get('Album', '').lower().strip()

                if title:  # only index if we have a title
                    key = (title, album) if album else (title, '')
                    self.lookup[key] = {
                        'artist': track.get('Artist', 'Unknown Artist'),
                        'album': track.get('Album'),
                        'title': track.get('Title'),
                    }

            console.print(f"[green]indexed {len(self.lookup)} tracks from library[/green]")

        except Exception as e:
            console.print(f"[yellow]warning: failed to load library: {e}[/yellow]")

    def enrich_row(self, row: pd.Series) -> pd.Series:
        """enrich a play activity row with artist info from library.

        args:
            row: pandas series representing a play activity record

        returns:
            enriched row with Artist_Name and enriched Track_Name
        """
        song_name = row.get('Song Name', '')
        album_name = row.get('Album Name', '')

        if pd.isna(song_name):
            song_name = ''
        if pd.isna(album_name):
            album_name = ''

        # try to find in library
        lookup_key = (song_name.lower().strip(), album_name.lower().strip())

        if lookup_key in self.lookup:
            track_info = self.lookup[lookup_key]
            row['Artist_Name'] = track_info['artist']
            row['Track_Name'] = track_info['title']
            if track_info['album']:
                row['Album_Name'] = track_info['album']
        else:
            # fallback: use song name as track, unknown artist
            row['Artist_Name'] = 'Unknown Artist'
            row['Track_Name'] = song_name if song_name else 'Unknown Track'

        return row

    def enrich_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        """enrich entire dataframe with artist info.

        args:
            df: dataframe of play activity records

        returns:
            enriched dataframe with Artist_Name and Track_Name columns
        """
        console.print("[cyan]enriching with library metadata...[/cyan]")

        enriched = df.apply(self.enrich_row, axis=1)

        # count matches
        known_artists = (enriched['Artist_Name'] != 'Unknown Artist').sum()
        console.print(f"[green]found artist info for {known_artists}/{len(df)} tracks[/green]")

        return enriched
