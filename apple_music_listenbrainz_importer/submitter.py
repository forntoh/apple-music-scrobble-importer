"""submitter for sending listens to listenbrainz."""

import time
from typing import Any

import pylistenbrainz
from pylistenbrainz import Listen
from pylistenbrainz.errors import (
    InvalidSubmitListensPayloadException,
    ListenBrainzAPIException,
)
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn

console = Console()


class ListenBrainzSubmitter:
    """handles submission of listens to listenbrainz api."""

    # listenbrainz api limits: be conservative
    MAX_LISTENS_PER_REQUEST = 100
    RATE_LIMIT_DELAY = 1.0  # seconds between requests
    MAX_RETRIES = 3  # retry failed batches up to 3 times
    RETRY_BACKOFF = 2.0  # exponential backoff multiplier

    def __init__(self, user_token: str, dry_run: bool = False):
        """initialize submitter with user token.

        args:
            user_token: listenbrainz api user token
            dry_run: if true, don't actually submit (for testing)
        """
        self.user_token = user_token
        self.dry_run = dry_run
        self.client = None

        if not dry_run:
            self.client = pylistenbrainz.ListenBrainz()
            # set_auth_token will be called during validate_token

        # stats
        self.total_submitted = 0
        self.total_failed = 0

    def validate_token(self) -> bool:
        """validate the user token by checking if we can authenticate.

        returns:
            true if token is valid
        """
        if not self.client:
            console.print("[yellow]skipping validation (dry run)[/yellow]")
            return True

        try:
            # set auth token (this also validates it)
            self.client.set_auth_token(self.user_token)
            console.print("[green]✓ listenbrainz token validated[/green]")
            return True
        except ListenBrainzAPIException as e:
            console.print(f"[red]✗ invalid token: {e}[/red]")
            return False
        except Exception as e:
            console.print(f"[red]✗ error validating token: {e}[/red]")
            return False

    def submit_listens(
        self,
        listens: list[dict[str, Any]],
        show_progress: bool = True
    ) -> tuple[int, int]:
        """submit listens to listenbrainz in batches.

        args:
            listens: list of listen objects in listenbrainz format
            show_progress: whether to show progress bar

        returns:
            tuple of (successful_count, failed_count)
        """
        if not listens:
            console.print("[yellow]no listens to submit[/yellow]")
            return (0, 0)

        if self.dry_run:
            console.print(f"[cyan]dry run: would submit {len(listens)} listens[/cyan]")
            return (len(listens), 0)

        # sort listens by timestamp (oldest first) for chronological order
        sorted_listens = sorted(listens, key=lambda x: x["listened_at"])

        # split into batches
        batches = [
            sorted_listens[i:i + self.MAX_LISTENS_PER_REQUEST]
            for i in range(0, len(sorted_listens), self.MAX_LISTENS_PER_REQUEST)
        ]

        successful = 0
        failed = 0

        if show_progress:
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(),
                TaskProgressColumn(),
                console=console,
            ) as progress:
                task = progress.add_task(
                    "[cyan]submitting listens...",
                    total=len(batches)
                )

                for i, batch in enumerate(batches):
                    success = self._submit_batch(batch, i + 1, len(batches))

                    if success:
                        successful += len(batch)
                    else:
                        failed += len(batch)

                    progress.update(task, advance=1)

                    # rate limiting
                    if i < len(batches) - 1:  # don't sleep after last batch
                        time.sleep(self.RATE_LIMIT_DELAY)
        else:
            for i, batch in enumerate(batches):
                success = self._submit_batch(batch, i + 1, len(batches))

                if success:
                    successful += len(batch)
                else:
                    failed += len(batch)

                # rate limiting
                if i < len(batches) - 1:
                    time.sleep(self.RATE_LIMIT_DELAY)

        self.total_submitted += successful
        self.total_failed += failed

        return (successful, failed)

    def _submit_batch(
        self,
        batch: list[dict[str, Any]],
        batch_num: int,
        total_batches: int
    ) -> bool:
        """submit a single batch of listens with retry logic.

        args:
            batch: list of listen objects
            batch_num: current batch number (1-indexed)
            total_batches: total number of batches

        returns:
            true if successful
        """
        # convert dict listens to Listen objects
        listen_objects = []
        for listen_dict in batch:
            listen_obj = Listen(
                track_name=listen_dict['track_metadata']['track_name'],
                artist_name=listen_dict['track_metadata']['artist_name'],
                listened_at=listen_dict['listened_at'],
                release_name=listen_dict['track_metadata'].get('release_name'),
                listening_from='apple_music'
            )
            listen_objects.append(listen_obj)

        # retry logic with exponential backoff
        for attempt in range(self.MAX_RETRIES):
            try:
                # pylistenbrainz expects submit_multiple_listens for historical data
                if self.client:
                    self.client.submit_multiple_listens(listen_objects)
                return True

            except InvalidSubmitListensPayloadException as e:
                # data validation error - don't retry
                console.print(
                    f"[red]batch {batch_num}/{total_batches} failed: "
                    f"invalid payload: {e}[/red]"
                )
                return False

            except ListenBrainzAPIException as e:
                # api error - don't retry (likely rate limit or auth issue)
                console.print(
                    f"[red]batch {batch_num}/{total_batches} failed: "
                    f"api error: {e}[/red]"
                )
                return False

            except Exception as e:
                # network error or unexpected error - retry
                error_msg = str(e)
                is_network_error = any(x in error_msg.lower() for x in [
                    'connection', 'timeout', 'reset', 'network'
                ])

                if is_network_error and attempt < self.MAX_RETRIES - 1:
                    # retry with exponential backoff
                    wait_time = self.RETRY_BACKOFF ** attempt
                    console.print(
                        f"[yellow]batch {batch_num}/{total_batches} "
                        f"network error (attempt {attempt + 1}/{self.MAX_RETRIES}), "
                        f"retrying in {wait_time:.1f}s...[/yellow]"
                    )
                    time.sleep(wait_time)
                    continue
                else:
                    # final attempt failed or non-network error
                    console.print(
                        f"[red]batch {batch_num}/{total_batches} failed: "
                        f"unexpected error: {e}[/red]"
                    )
                    return False

        return False

    def get_stats(self) -> dict[str, int]:
        """get submission statistics.

        returns:
            dict with total_submitted and total_failed counts
        """
        return {
            "total_submitted": self.total_submitted,
            "total_failed": self.total_failed,
        }
