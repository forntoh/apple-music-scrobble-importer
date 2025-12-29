"""mapper for converting apple music data to listenbrainz format."""

from datetime import datetime
from typing import Any

import pandas as pd
from rich.console import Console

console = Console()


class ListenMapper:
    """maps apple music play records to listenbrainz listen format."""

    # listenbrainz criteria: ≥50% of track or ≥4 minutes
    MIN_PLAY_PERCENTAGE = 0.5
    MIN_PLAY_DURATION_MS = 4 * 60 * 1000  # 4 minutes in milliseconds

    def __init__(
        self,
        apply_filters: bool = True,
        min_play_percentage: float = MIN_PLAY_PERCENTAGE,
        min_play_duration_ms: int = MIN_PLAY_DURATION_MS,
    ):
        """initialize mapper with filtering options.

        args:
            apply_filters: whether to filter based on play criteria
            min_play_percentage: minimum percentage of track to consider as "listened"
            min_play_duration_ms: minimum play duration in milliseconds
        """
        self.apply_filters = apply_filters
        self.min_play_percentage = min_play_percentage
        self.min_play_duration_ms = min_play_duration_ms

    def should_include_listen(self, row: pd.Series) -> bool:
        """determine if a play record should be included as a listen.

        args:
            row: pandas series representing a single play record

        returns:
            true if the record meets listen criteria
        """
        if not self.apply_filters:
            return True

        # get play duration and track duration
        play_duration = row.get("Play Duration Milliseconds", 0)
        track_duration = row.get("Media Duration In Milliseconds", 0)

        # skip if no valid duration data
        if pd.isna(play_duration) or pd.isna(track_duration) or track_duration == 0:
            return False

        # check if played ≥50% or ≥4 minutes
        play_percentage = play_duration / track_duration
        meets_percentage = play_percentage >= self.min_play_percentage
        meets_duration = play_duration >= self.min_play_duration_ms

        return meets_percentage or meets_duration

    def get_artist_and_track(self, row: pd.Series) -> tuple[str, str]:
        """get artist and track from row (expects enriched data).

        args:
            row: pandas series representing a play record

        returns:
            tuple of (artist, track_title)
        """
        # check if we have enriched data
        if 'Artist_Name' in row.index and 'Track_Name' in row.index:
            artist = row.get('Artist_Name', 'Unknown Artist')
            track = row.get('Track_Name', 'Unknown Track')

            if pd.isna(artist):
                artist = 'Unknown Artist'
            if pd.isna(track):
                track = 'Unknown Track'

            return (str(artist), str(track))

        # fallback to song name only
        song_name = row.get('Song Name', '')
        if pd.isna(song_name) or not song_name:
            return ("Unknown Artist", "Unknown Track")

        return ("Unknown Artist", str(song_name))

    def map_to_listen(self, row: pd.Series) -> dict[str, Any] | None:
        """map a single apple music play record to listenbrainz listen format.

        args:
            row: pandas series representing a single play record

        returns:
            dict in listenbrainz format, or none if should be filtered
        """
        # check if we should include this listen
        if not self.should_include_listen(row):
            return None

        # parse timestamp
        timestamp_str = row.get("Event End Timestamp")
        if pd.isna(timestamp_str):
            return None

        try:
            timestamp = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
            listened_at = int(timestamp.timestamp())
        except (ValueError, AttributeError):
            console.print(f"[yellow]warning: invalid timestamp: {timestamp_str}[/yellow]")
            return None

        # get artist and track
        artist, track = self.get_artist_and_track(row)

        # get additional metadata
        album = row.get("Album Name")
        if pd.isna(album):
            album = None

        # build listenbrainz listen object
        listen = {
            "listened_at": listened_at,
            "track_metadata": {
                "artist_name": artist,
                "track_name": track,
            }
        }

        # add optional fields if available
        if album:
            listen["track_metadata"]["release_name"] = album

        return listen

    def filter_and_map(self, df: pd.DataFrame) -> list[dict[str, Any]]:
        """filter and map a dataframe of apple music records to listenbrainz format.

        args:
            df: dataframe of apple music play records

        returns:
            list of listen objects in listenbrainz format
        """
        listens = []

        for _, row in df.iterrows():
            listen = self.map_to_listen(row)
            if listen:
                listens.append(listen)

        console.print(f"[green]mapped {len(listens)} listens from {len(df)} records[/green]")

        return listens
