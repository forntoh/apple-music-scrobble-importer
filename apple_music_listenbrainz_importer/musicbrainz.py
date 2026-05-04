"""helpers for matching Apple Music favorites to MusicBrainz recordings."""

import json
import re
import time
from pathlib import Path
from typing import Any

import requests
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn

from .favorites import normalize_text

console = Console()


class MusicBrainzMatcher:
    """Resolve favorite tracks to MusicBrainz recording IDs conservatively."""

    SEARCH_URL = "https://musicbrainz.org/ws/2/recording/"
    REQUEST_DELAY = 1.0
    DEFAULT_LIMIT = 5

    def __init__(self, cache_path: str | Path | None = None):
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "apple-music-listenbrainz-importer/0.1.0 (favorites import)",
                "Accept": "application/json",
            }
        )
        self._last_request_at = 0.0
        self._cache: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.cache_path = Path(cache_path) if cache_path else None
        self._dirty_cache = False
        self._load_cache()

    def _load_cache(self):
        """Load previously resolved matches from disk."""
        if not self.cache_path or not self.cache_path.exists():
            return

        try:
            with open(self.cache_path, "r") as handle:
                payload = json.load(handle)
        except Exception as exc:
            console.print(f"[yellow]warning: failed to load favorites cache: {exc}[/yellow]")
            return

        for entry in payload:
            key = (
                normalize_text(entry.get("artist_name")),
                normalize_text(entry.get("track_name")),
                normalize_text(entry.get("release_name")),
            )
            self._cache[key] = entry["result"]

        console.print(f"[green]loaded {len(self._cache):,} cached musicbrainz matches[/green]")

    def _save_cache(self):
        """Persist resolved matches to disk."""
        if not self.cache_path or not self._dirty_cache:
            return

        payload = []
        for (artist_name, track_name, release_name), result in self._cache.items():
            payload.append(
                {
                    "artist_name": artist_name,
                    "track_name": track_name,
                    "release_name": release_name,
                    "result": result,
                }
            )

        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.cache_path, "w") as handle:
            json.dump(payload, handle)
        self._dirty_cache = False

    def resolve_favorites(self, favorites: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Resolve MusicBrainz recording IDs for all favorites."""
        resolved = []
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=console,
        ) as progress:
            task = progress.add_task("[cyan]matching favorites on musicbrainz...", total=len(favorites))
            for index, favorite in enumerate(favorites, start=1):
                resolved.append(self.resolve_favorite(favorite))
                progress.update(task, advance=1)
                if index % 25 == 0:
                    self._save_cache()
        self._save_cache()
        return resolved

    def resolve_favorite(self, favorite: dict[str, Any]) -> dict[str, Any]:
        """Resolve a single favorite to a MusicBrainz recording."""
        artist_name = favorite.get("artist_name")
        track_name = favorite.get("track_name")
        release_name = favorite.get("release_name") or ""

        if not artist_name or not track_name:
            favorite = favorite.copy()
            favorite.update(
                {
                    "match_status": "unresolved_metadata",
                    "recording_mbid": None,
                    "match_reason": "missing artist or track metadata",
                }
            )
            return favorite

        cache_key = (
            normalize_text(artist_name),
            normalize_text(track_name),
            normalize_text(release_name),
        )
        if cache_key in self._cache:
            return favorite | self._cache[cache_key]

        candidates = self._search_with_fallbacks(favorite)
        match = self._pick_match(favorite, candidates)
        self._cache[cache_key] = match
        self._dirty_cache = True
        return favorite | match

    def _search_with_fallbacks(self, favorite: dict[str, Any]) -> list[dict[str, Any]]:
        """Search MusicBrainz using a few increasingly broad queries."""
        seen_ids: set[str] = set()
        candidates: list[dict[str, Any]] = []

        for query in self._build_queries(favorite):
            for candidate in self._search_recordings(query):
                candidate_id = candidate.get("id")
                if not candidate_id or candidate_id in seen_ids:
                    continue
                seen_ids.add(candidate_id)
                candidates.append(candidate)

            if candidates:
                break

        return candidates

    def _build_queries(self, favorite: dict[str, Any]) -> list[str]:
        """Build increasingly broad MusicBrainz recording queries."""
        title = favorite["track_name"]
        artist = favorite["artist_name"]
        release_name = favorite.get("release_name")
        primary_artist = self._primary_artist_name(artist)
        stripped_title = self._strip_track_variants(title)

        queries = [self._compose_query(title, artist, None)]
        queries.append(self._compose_query(title, primary_artist, None))

        if stripped_title != title:
            queries.append(self._compose_query(stripped_title, primary_artist, None))

        return list(dict.fromkeys(query for query in queries if query))

    def _compose_query(self, title: str, artist: str | None, release_name: str | None) -> str:
        """Compose a single MusicBrainz search query."""
        terms = [f'recording:"{self._escape_query(title)}"']
        if artist:
            terms.append(f'artist:"{self._escape_query(artist)}"')
        if release_name:
            terms.append(f'release:"{self._escape_query(release_name)}"')
        return " AND ".join(terms)

    def _search_recordings(self, query: str) -> list[dict[str, Any]]:
        """Search MusicBrainz recordings."""
        self._respect_rate_limit()
        response = self.session.get(
            self.SEARCH_URL,
            params={"query": query, "fmt": "json", "limit": self.DEFAULT_LIMIT},
            timeout=30,
        )
        self._last_request_at = time.time()
        response.raise_for_status()
        payload = response.json()
        return payload.get("recordings", [])

    def _pick_match(
        self,
        favorite: dict[str, Any],
        candidates: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Choose a single conservative match from MusicBrainz results."""
        if not candidates:
            return {
                "match_status": "no_match",
                "recording_mbid": None,
                "match_reason": "no MusicBrainz recording matches",
            }

        scored = []
        for candidate in candidates:
            scored.append((self._score_candidate(favorite, candidate), candidate))

        scored.sort(key=lambda item: item[0], reverse=True)
        best_score, best_candidate = scored[0]
        second_score = scored[1][0] if len(scored) > 1 else -1

        if best_score < 120:
            return {
                "match_status": "ambiguous",
                "recording_mbid": None,
                "match_reason": f"best candidate score too low ({best_score})",
            }

        if second_score >= best_score - 5:
            return {
                "match_status": "ambiguous",
                "recording_mbid": None,
                "match_reason": "multiple MusicBrainz candidates look equally good",
            }

        return {
            "match_status": "matched",
            "recording_mbid": best_candidate.get("id"),
            "match_reason": f"matched with score {best_score}",
            "matched_recording_title": best_candidate.get("title"),
            "matched_artist_credit": self._candidate_artist_credit(best_candidate),
        }

    def _score_candidate(self, favorite: dict[str, Any], candidate: dict[str, Any]) -> int:
        """Score a candidate for conservative automatic matching."""
        score = 0
        favorite_title = normalize_text(favorite.get("track_name"))
        favorite_artist = normalize_text(favorite.get("artist_name"))
        favorite_primary_artist = normalize_text(self._primary_artist_name(favorite.get("artist_name") or ""))
        favorite_stripped_title = normalize_text(self._strip_track_variants(favorite.get("track_name") or ""))
        favorite_release = normalize_text(favorite.get("release_name"))
        candidate_title = normalize_text(candidate.get("title"))
        candidate_artist = normalize_text(self._candidate_artist_credit(candidate))
        candidate_releases = [
            normalize_text(release.get("title")) for release in candidate.get("releases", [])
        ]

        if favorite_title and favorite_title == candidate_title:
            score += 60
        elif favorite_stripped_title and favorite_stripped_title == candidate_title:
            score += 50
        elif favorite_title and self._loose_match(favorite_title, candidate_title):
            score += 30

        if favorite_artist and favorite_artist == candidate_artist:
            score += 45
        elif favorite_primary_artist and favorite_primary_artist == candidate_artist:
            score += 35
        elif favorite_artist and self._loose_match(favorite_artist, candidate_artist):
            score += 20

        if favorite_release and favorite_release in candidate_releases:
            score += 20

        duration_ms = favorite.get("duration_ms")
        candidate_length = candidate.get("length")
        if duration_ms and candidate_length:
            difference = abs(int(duration_ms) - int(candidate_length))
            if difference <= 3000:
                score += 25
            elif difference <= 10000:
                score += 10

        try:
            score += int(candidate.get("score", 0))
        except (TypeError, ValueError):
            pass

        return score

    def _respect_rate_limit(self):
        """Respect MusicBrainz request rate limits."""
        elapsed = time.time() - self._last_request_at
        remaining = self.REQUEST_DELAY - elapsed
        if remaining > 0:
            time.sleep(remaining)

    @staticmethod
    def _candidate_artist_credit(candidate: dict[str, Any]) -> str:
        """Flatten candidate artist credit into a comparable string."""
        artists = []
        for credit in candidate.get("artist-credit", []):
            name = credit.get("name")
            if name:
                artists.append(name)
        return ", ".join(artists)

    @staticmethod
    def _escape_query(value: str) -> str:
        """Escape quotes for MusicBrainz Lucene queries."""
        return value.replace('"', '\\"')

    @staticmethod
    def _loose_match(left: str, right: str) -> bool:
        """Allow small formatting differences in names."""
        left_tokens = set(MusicBrainzMatcher._tokenize(left))
        right_tokens = set(MusicBrainzMatcher._tokenize(right))
        if not left_tokens or not right_tokens:
            return False
        overlap = len(left_tokens & right_tokens)
        return overlap >= min(len(left_tokens), len(right_tokens))

    @staticmethod
    def _tokenize(value: str) -> list[str]:
        """Tokenize comparable text values."""
        return [token for token in re.split(r"[^a-z0-9]+", value.lower()) if token]

    @staticmethod
    def _primary_artist_name(value: str) -> str:
        """Use the lead artist name when Apple includes multiple collaborators."""
        for separator in [",", " & ", " feat. ", " featuring "]:
            if separator in value:
                return value.split(separator, 1)[0].strip()
        return value.strip()

    @staticmethod
    def _strip_track_variants(value: str) -> str:
        """Strip common featuring and edit suffixes from track names."""
        value = re.sub(r"\s*\(feat\.[^)]+\)", "", value, flags=re.IGNORECASE)
        value = re.sub(r"\s*\[feat\.[^\]]+\]", "", value, flags=re.IGNORECASE)
        value = re.sub(r"\s*\[(edit|remix)\]", "", value, flags=re.IGNORECASE)
        value = re.sub(r"\s*\((edit|remix)\)", "", value, flags=re.IGNORECASE)
        return value.strip()
