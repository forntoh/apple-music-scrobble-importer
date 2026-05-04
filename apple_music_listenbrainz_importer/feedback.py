"""submit Apple Music song favorites to ListenBrainz feedback."""

import time
from typing import Any

import requests
from pylistenbrainz import ListenBrainz
from pylistenbrainz.errors import ListenBrainzAPIException
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn

console = Console()


class ListenBrainzFeedbackSubmitter:
    """Submit song feedback to ListenBrainz."""

    FEEDBACK_URL = "https://api.listenbrainz.org/1/feedback/recording-feedback"
    RATE_LIMIT_DELAY = 1.0
    MAX_RETRIES = 3
    RETRY_BACKOFF = 2.0

    def __init__(self, user_token: str, dry_run: bool = False):
        self.user_token = user_token
        self.dry_run = dry_run
        self.client = ListenBrainz()
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Token {user_token}",
                "Content-Type": "application/json",
                "User-Agent": "apple-music-listenbrainz-importer/0.1.0 (favorites import)",
            }
        )

    def validate_token(self) -> bool:
        """Validate the ListenBrainz token."""
        if self.dry_run:
            console.print("[cyan]skipping token validation (dry run)[/cyan]")
            return True

        try:
            self.client.set_auth_token(self.user_token)
            console.print("[green]✓ listenbrainz token validated[/green]")
            return True
        except ListenBrainzAPIException as exc:
            console.print(f"[red]✗ invalid token: {exc}[/red]")
            return False
        except Exception as exc:
            console.print(f"[red]✗ error validating token: {exc}[/red]")
            return False

    def submit_feedback(
        self,
        favorites: list[dict[str, Any]],
        show_progress: bool = True,
    ) -> tuple[int, int]:
        """Submit matched favorites to ListenBrainz."""
        matched = [favorite for favorite in favorites if favorite.get("match_status") == "matched"]
        if self.dry_run:
            console.print(f"[cyan]dry run: would submit {len(matched)} favorites[/cyan]")
            return (len(matched), 0)

        if not matched:
            console.print("[yellow]no matched favorites to submit[/yellow]")
            return (0, 0)

        successful = 0
        failed = 0

        iterator = matched
        if show_progress:
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(),
                TaskProgressColumn(),
                console=console,
            ) as progress:
                task = progress.add_task("[cyan]submitting favorites...", total=len(matched))
                for index, favorite in enumerate(matched):
                    if self._submit_single_feedback(favorite):
                        successful += 1
                    else:
                        failed += 1
                    progress.update(task, advance=1)
                    if index < len(matched) - 1:
                        time.sleep(self.RATE_LIMIT_DELAY)
        else:
            for index, favorite in enumerate(iterator):
                if self._submit_single_feedback(favorite):
                    successful += 1
                else:
                    failed += 1
                if index < len(matched) - 1:
                    time.sleep(self.RATE_LIMIT_DELAY)

        return (successful, failed)

    def _submit_single_feedback(self, favorite: dict[str, Any]) -> bool:
        """Submit a single feedback item with retries for transient failures."""
        payload = {
            "score": favorite["feedback_score"],
            "recording_mbid": favorite["recording_mbid"],
        }

        for attempt in range(self.MAX_RETRIES):
            try:
                response = self.session.post(self.FEEDBACK_URL, json=payload, timeout=30)
                response.raise_for_status()
                return True
            except requests.HTTPError as exc:
                message = self._read_error_message(exc.response)
                console.print(
                    f"[red]failed feedback for {self._describe_favorite(favorite)}: {message}[/red]"
                )
                return False
            except requests.RequestException as exc:
                if attempt < self.MAX_RETRIES - 1:
                    wait_time = self.RETRY_BACKOFF ** attempt
                    console.print(
                        f"[yellow]network error submitting {self._describe_favorite(favorite)} "
                        f"(attempt {attempt + 1}/{self.MAX_RETRIES}), retrying in {wait_time:.1f}s...[/yellow]"
                    )
                    time.sleep(wait_time)
                    continue

                console.print(
                    f"[red]failed feedback for {self._describe_favorite(favorite)}: {exc}[/red]"
                )
                return False

        return False

    @staticmethod
    def _read_error_message(response: requests.Response | None) -> str:
        """Extract a useful error message from a failed response."""
        if response is None:
            return "unknown error"
        try:
            payload = response.json()
        except ValueError:
            return response.text.strip() or f"HTTP {response.status_code}"
        return payload.get("error") or payload.get("message") or f"HTTP {response.status_code}"

    @staticmethod
    def _describe_favorite(favorite: dict[str, Any]) -> str:
        """Describe a favorite entry for logs."""
        return f"{favorite.get('artist_name', 'Unknown Artist')} - {favorite.get('track_name', 'Unknown Track')}"
