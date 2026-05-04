"""helpers for importing Apple Music song favorites."""

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from rich.console import Console

console = Console()


def normalize_text(value: str | None) -> str:
    """Normalize text for exact comparisons."""
    if not value:
        return ""
    return " ".join(str(value).strip().lower().split())


class FavoriteTracksParser:
    """Parse Apple Music song favorites and enrich them with library metadata."""

    def __init__(
        self,
        favorites_csv_path: str | Path,
        library_json_path: str | Path | None = None,
    ):
        self.favorites_path = Path(favorites_csv_path)
        self.library_path = Path(library_json_path) if library_json_path else None
        self.library_by_apple_id: dict[str, dict[str, Any]] = {}

        if not self.favorites_path.exists():
            raise FileNotFoundError(f"favorites csv not found: {favorites_csv_path}")

        self._load_library()

    def _load_library(self):
        """Load Apple library tracks keyed by Apple Music track identifier."""
        if not self.library_path or not self.library_path.exists():
            return

        try:
            with open(self.library_path, "r") as handle:
                tracks = json.load(handle)
        except Exception as exc:
            console.print(f"[yellow]warning: failed to load library json: {exc}[/yellow]")
            return

        for track in tracks:
            apple_id = track.get("Apple Music Track Identifier")
            if apple_id is not None:
                self.library_by_apple_id[str(apple_id)] = track

        console.print(
            f"[green]loaded {len(self.library_by_apple_id):,} library tracks for favorites enrichment[/green]"
        )

    def parse_song_favorites(self) -> list[dict[str, Any]]:
        """Parse and enrich only song favorites from the Apple export."""
        console.print(f"[cyan]parsing favorites csv:[/cyan] {self.favorites_path}")

        with open(self.favorites_path, newline="") as handle:
            rows = list(csv.DictReader(handle))

        song_rows = [row for row in rows if row.get("Favorite Type") == "Song"]
        favorites = [self._build_favorite(row) for row in song_rows]

        library_matches = sum(fav["metadata_source"] == "library" for fav in favorites)
        fallback_matches = sum(fav["metadata_source"] == "item_description" for fav in favorites)
        unresolved = sum(fav["metadata_source"] == "unresolved" for fav in favorites)

        console.print(f"[green]loaded {len(favorites):,} song favorites[/green]")
        console.print(f"  - from library: {library_matches:,}")
        console.print(f"  - from item description: {fallback_matches:,}")
        console.print(f"  - unresolved metadata: {unresolved:,}")

        return favorites

    def _build_favorite(self, row: dict[str, str]) -> dict[str, Any]:
        """Build a normalized favorite entry."""
        item_reference = row.get("Item Reference", "").strip()
        preference = row.get("Preference", "").strip().upper()
        item_description = row.get("Item Description", "").strip()
        library_track = self.library_by_apple_id.get(item_reference)

        favorite = {
            "favorite_type": row.get("Favorite Type", ""),
            "item_reference": item_reference,
            "item_description": item_description,
            "last_modified": self._parse_timestamp(row.get("Last Modified", "")),
            "preference": preference,
            "feedback_score": self._preference_to_score(preference),
            "artist_name": None,
            "track_name": None,
            "release_name": None,
            "release_year": None,
            "duration_ms": None,
            "metadata_source": "unresolved",
        }

        if library_track:
            favorite.update(
                {
                    "artist_name": library_track.get("Artist"),
                    "track_name": library_track.get("Title"),
                    "release_name": library_track.get("Album"),
                    "release_year": library_track.get("Track Year"),
                    "duration_ms": library_track.get("Track Duration"),
                    "metadata_source": "library",
                }
            )
            return favorite

        artist_name, track_name = self._parse_item_description(item_description)
        if artist_name and track_name:
            favorite.update(
                {
                    "artist_name": artist_name,
                    "track_name": track_name,
                    "metadata_source": "item_description",
                }
            )

        return favorite

    @staticmethod
    def _parse_item_description(item_description: str) -> tuple[str | None, str | None]:
        """Parse Apple favorites descriptions in `Artist - Track` format."""
        if " - " not in item_description:
            return (None, None)

        artist_name, track_name = item_description.split(" - ", 1)
        artist_name = artist_name.strip()
        track_name = track_name.strip()
        if not artist_name or not track_name:
            return (None, None)
        return (artist_name, track_name)

    @staticmethod
    def _parse_timestamp(value: str) -> datetime | None:
        """Parse Apple timestamp strings."""
        value = value.strip()
        if not value:
            return None
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    @staticmethod
    def _preference_to_score(preference: str) -> int | None:
        """Map Apple favorite preference to ListenBrainz feedback score."""
        if preference == "LIKE":
            return 1
        if preference == "DISLIKE":
            return -1
        return None
