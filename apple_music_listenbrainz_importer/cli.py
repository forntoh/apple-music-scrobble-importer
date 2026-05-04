"""command line interface for apple music to listenbrainz importer."""

import sys
from collections import Counter
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .enricher import LibraryEnricher
from .enricher_v2 import EnhancedLibraryEnricher
from .favorites import FavoriteTracksParser
from .feedback import ListenBrainzFeedbackSubmitter
from .mapper import ListenMapper
from .musicbrainz import MusicBrainzMatcher
from .parser import AppleMusicParser
from .submitter import ListenBrainzSubmitter

console = Console()


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """import apple music listening history to listenbrainz."""
    pass


@cli.command()
@click.argument("csv_file", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--token",
    "-t",
    envvar="LISTENBRAINZ_TOKEN",
    required=True,
    help="listenbrainz user token (or set LISTENBRAINZ_TOKEN env var)",
)
@click.option(
    "--dry-run",
    "-d",
    is_flag=True,
    help="parse and map data without submitting to listenbrainz",
)
@click.option(
    "--yes",
    "-y",
    is_flag=True,
    help="skip confirmation prompt",
)
@click.option(
    "--no-filter",
    is_flag=True,
    help="don't filter listens (submit all plays regardless of duration)",
)
@click.option(
    "--min-percentage",
    type=float,
    default=0.5,
    help="minimum percentage of track played to count as listen (default: 0.5)",
)
@click.option(
    "--min-duration",
    type=int,
    default=240,
    help="minimum play duration in seconds to count as listen (default: 240 = 4min)",
)
def import_csv(
    csv_file: Path,
    token: str,
    dry_run: bool,
    yes: bool,
    no_filter: bool,
    min_percentage: float,
    min_duration: int,
):
    """import apple music play activity csv to listenbrainz.

    csv_file: path to 'Apple Music Play Activity.csv' file
    """
    console.print(Panel.fit(
        "[bold cyan]apple music → listenbrainz importer[/bold cyan]",
        border_style="cyan"
    ))

    # step 1: parse csv
    console.print("\n[bold]step 1/5:[/bold] parsing csv file")
    try:
        parser = AppleMusicParser(csv_file)
        df = parser.parse()
    except Exception as e:
        console.print(f"[red]error parsing csv: {e}[/red]")
        sys.exit(1)

    # step 2: auto-discover and enrich with metadata
    console.print("\n[bold]step 2/5:[/bold] auto-discovering metadata files")

    # auto-discover enrichment files in same directory as csv
    csv_dir = csv_file.parent
    library_json = csv_dir / "Apple Music Library Tracks.json"
    track_history = csv_dir / "Apple Music - Track Play History.csv"

    # check what exists
    has_library = library_json.exists()
    has_history = track_history.exists()

    if has_library:
        console.print(f"[green]found library json: {library_json.name}[/green]")
    if has_history:
        console.print(f"[green]found track history: {track_history.name}[/green]")

    if has_library or has_history:
        try:
            enricher = EnhancedLibraryEnricher(
                library_json_path=library_json if has_library else None,
                track_history_csv_path=track_history if has_history else None
            )
            df = enricher.enrich_dataframe(df)
        except Exception as e:
            console.print(f"[yellow]warning: enrichment failed: {e}[/yellow]")
            console.print("[yellow]continuing without enrichment[/yellow]")
    else:
        console.print("[yellow]no metadata files found in directory[/yellow]")
        console.print("[yellow]artist info will be limited[/yellow]")

    # step 3: filter and map to listenbrainz format
    console.print("\n[bold]step 3/5:[/bold] mapping to listenbrainz format")

    apply_filters = not no_filter
    mapper = ListenMapper(
        apply_filters=apply_filters,
        min_play_percentage=min_percentage,
        min_play_duration_ms=min_duration * 1000,
    )

    try:
        listens = mapper.filter_and_map(df)
    except Exception as e:
        console.print(f"[red]error mapping data: {e}[/red]")
        sys.exit(1)

    if not listens:
        console.print("[yellow]no listens to submit after filtering[/yellow]")
        sys.exit(0)

    # show summary
    console.print("\n[bold]summary:[/bold]")
    summary_table = Table(show_header=False, box=None)
    summary_table.add_row("total records in csv:", f"{len(df):,}")
    summary_table.add_row("listens after filtering:", f"{len(listens):,}")
    if apply_filters:
        filtered_count = len(df) - len(listens)
        summary_table.add_row("filtered out:", f"{filtered_count:,}")
    console.print(summary_table)

    # step 4: validate token
    console.print("\n[bold]step 4/5:[/bold] validating listenbrainz token")

    submitter = ListenBrainzSubmitter(token, dry_run=dry_run)

    if not dry_run:
        if not submitter.validate_token():
            console.print("[red]invalid token. exiting.[/red]")
            sys.exit(1)
    else:
        console.print("[cyan]skipping token validation (dry run)[/cyan]")

    # step 5: submit
    console.print("\n[bold]step 5/5:[/bold] submitting to listenbrainz")

    if dry_run:
        console.print("[cyan]dry run mode - no data will be submitted[/cyan]")

    # ask for confirmation unless dry run or --yes flag
    if not dry_run and not yes:
        if not click.confirm(f"\nsubmit {len(listens):,} listens to listenbrainz?"):
            console.print("[yellow]cancelled by user[/yellow]")
            sys.exit(0)

    try:
        successful, failed = submitter.submit_listens(listens)

        # final summary
        console.print("\n[bold green]✓ import complete![/bold green]")

        results_table = Table(show_header=False, box=None)
        results_table.add_row("successfully submitted:", f"[green]{successful:,}[/green]")
        if failed > 0:
            results_table.add_row("failed:", f"[red]{failed:,}[/red]")

        console.print(results_table)

    except KeyboardInterrupt:
        console.print("\n[yellow]interrupted by user[/yellow]")
        sys.exit(1)
    except Exception as e:
        console.print(f"\n[red]error during submission: {e}[/red]")
        sys.exit(1)


@cli.command()
@click.argument("csv_file", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--no-filter",
    is_flag=True,
    help="show all records (don't apply listen filters)",
)
def analyze(csv_file: Path, no_filter: bool):
    """analyze apple music csv without importing.

    shows statistics and sample data to help understand what will be imported.
    """
    console.print(Panel.fit(
        "[bold cyan]apple music data analyzer[/bold cyan]",
        border_style="cyan"
    ))

    # parse csv
    console.print("\n[cyan]parsing csv file...[/cyan]")
    try:
        parser = AppleMusicParser(csv_file)
        df = parser.parse()
    except Exception as e:
        console.print(f"[red]error: {e}[/red]")
        sys.exit(1)

    # auto-discover and enrich with metadata
    csv_dir = csv_file.parent
    library_json = csv_dir / "Apple Music Library Tracks.json"
    track_history = csv_dir / "Apple Music - Track Play History.csv"

    has_library = library_json.exists()
    has_history = track_history.exists()

    if has_library or has_history:
        console.print("\n[cyan]enriching with metadata...[/cyan]")
        try:
            enricher = EnhancedLibraryEnricher(
                library_json_path=library_json if has_library else None,
                track_history_csv_path=track_history if has_history else None
            )
            df = enricher.enrich_dataframe(df)
        except Exception as e:
            console.print(f"[yellow]warning: enrichment failed: {e}[/yellow]")

    # basic stats
    console.print("\n[bold]basic statistics:[/bold]")
    stats_table = Table(show_header=False, box=None)
    stats_table.add_row("total records:", f"{len(df):,}")

    # date range
    if "Event End Timestamp" in df.columns:
        df["timestamp"] = df["Event End Timestamp"].apply(
            lambda x: parser.parse_timestamp(x) if not isinstance(x, float) else None
        )
        min_date = df["timestamp"].min()
        max_date = df["timestamp"].max()
        stats_table.add_row("date range:", f"{min_date} to {max_date}")

    console.print(stats_table)

    # apply filtering
    apply_filters = not no_filter
    mapper = ListenMapper(apply_filters=apply_filters)

    listens = mapper.filter_and_map(df)

    console.print("\n[bold]after filtering:[/bold]")
    filter_table = Table(show_header=False, box=None)
    filter_table.add_row("valid listens:", f"{len(listens):,}")
    filter_table.add_row("filtered out:", f"{len(df) - len(listens):,}")
    console.print(filter_table)

    # show sample listens
    if listens:
        console.print("\n[bold]sample listens (first 5):[/bold]")
        sample_table = Table(show_header=True)
        sample_table.add_column("timestamp", style="cyan")
        sample_table.add_column("artist", style="yellow")
        sample_table.add_column("track", style="green")
        sample_table.add_column("album", style="blue")

        from datetime import datetime

        for listen in listens[:5]:
            timestamp = datetime.fromtimestamp(listen["listened_at"])
            artist = listen["track_metadata"]["artist_name"]
            track = listen["track_metadata"]["track_name"]
            album = listen["track_metadata"].get("release_name", "")

            sample_table.add_row(
                str(timestamp),
                artist[:30],
                track[:40],
                album[:30] if album else "-"
            )

        console.print(sample_table)


@cli.command()
@click.argument("favorites_csv", type=click.Path(exists=True, path_type=Path))
def analyze_favorites(favorites_csv: Path):
    """analyze Apple Music song favorites without importing."""
    console.print(Panel.fit(
        "[bold cyan]apple music favorites analyzer[/bold cyan]",
        border_style="cyan"
    ))

    library_json = favorites_csv.parent / "Apple Music Library Tracks.json"
    parser = FavoriteTracksParser(
        favorites_csv_path=favorites_csv,
        library_json_path=library_json if library_json.exists() else None,
    )
    favorites = parser.parse_song_favorites()

    preference_counts = Counter(favorite["preference"] for favorite in favorites)
    source_counts = Counter(favorite["metadata_source"] for favorite in favorites)

    console.print("\n[bold]favorites summary:[/bold]")
    summary_table = Table(show_header=False, box=None)
    summary_table.add_row("song favorites:", f"{len(favorites):,}")
    summary_table.add_row("likes:", f"{preference_counts.get('LIKE', 0):,}")
    summary_table.add_row("dislikes:", f"{preference_counts.get('DISLIKE', 0):,}")
    summary_table.add_row("library metadata matches:", f"{source_counts.get('library', 0):,}")
    summary_table.add_row("description fallback matches:", f"{source_counts.get('item_description', 0):,}")
    summary_table.add_row("unresolved metadata:", f"{source_counts.get('unresolved', 0):,}")
    console.print(summary_table)

    if favorites:
        console.print("\n[bold]sample favorites (first 5):[/bold]")
        sample_table = Table(show_header=True)
        sample_table.add_column("preference", style="cyan")
        sample_table.add_column("artist", style="yellow")
        sample_table.add_column("track", style="green")
        sample_table.add_column("album", style="blue")
        sample_table.add_column("source", style="magenta")

        for favorite in favorites[:5]:
            sample_table.add_row(
                favorite.get("preference", "")[:10],
                str(favorite.get("artist_name") or "-")[:30],
                str(favorite.get("track_name") or favorite.get("item_description") or "-")[:40],
                str(favorite.get("release_name") or "-")[:30],
                favorite.get("metadata_source", "-")[:20],
            )

        console.print(sample_table)


@cli.command()
@click.argument("favorites_csv", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--token",
    "-t",
    envvar="LISTENBRAINZ_TOKEN",
    required=True,
    help="listenbrainz user token (or set LISTENBRAINZ_TOKEN env var)",
)
@click.option(
    "--dry-run",
    "-d",
    is_flag=True,
    help="parse and resolve favorites without submitting feedback",
)
@click.option(
    "--yes",
    "-y",
    is_flag=True,
    help="skip confirmation prompt",
)
def import_favorites(favorites_csv: Path, token: str, dry_run: bool, yes: bool):
    """import Apple Music song favorites as ListenBrainz feedback."""
    console.print(Panel.fit(
        "[bold cyan]apple music favorites → listenbrainz[/bold cyan]",
        border_style="cyan"
    ))

    console.print("\n[bold]step 1/4:[/bold] parsing favorites csv")
    library_json = favorites_csv.parent / "Apple Music Library Tracks.json"
    parser = FavoriteTracksParser(
        favorites_csv_path=favorites_csv,
        library_json_path=library_json if library_json.exists() else None,
    )

    try:
        favorites = parser.parse_song_favorites()
    except Exception as e:
        console.print(f"[red]error parsing favorites csv: {e}[/red]")
        sys.exit(1)

    if not favorites:
        console.print("[yellow]no song favorites found[/yellow]")
        sys.exit(0)

    console.print("\n[bold]step 2/4:[/bold] resolving musicbrainz recordings")
    cache_path = favorites_csv.parent / ".apple-music-favorites-musicbrainz-cache.json"
    matcher = MusicBrainzMatcher(cache_path=cache_path)
    console.print(f"[cyan]using match cache:[/cyan] {cache_path}")

    try:
        favorites = matcher.resolve_favorites(favorites)
    except Exception as e:
        console.print(f"[red]error resolving recordings: {e}[/red]")
        sys.exit(1)

    match_counts = Counter(favorite["match_status"] for favorite in favorites)
    preference_counts = Counter(favorite["preference"] for favorite in favorites)
    metadata_counts = Counter(favorite["metadata_source"] for favorite in favorites)

    console.print("\n[bold]summary:[/bold]")
    summary_table = Table(show_header=False, box=None)
    summary_table.add_row("song favorites:", f"{len(favorites):,}")
    summary_table.add_row("likes:", f"{preference_counts.get('LIKE', 0):,}")
    summary_table.add_row("dislikes:", f"{preference_counts.get('DISLIKE', 0):,}")
    summary_table.add_row("library metadata matches:", f"{metadata_counts.get('library', 0):,}")
    summary_table.add_row("description fallback matches:", f"{metadata_counts.get('item_description', 0):,}")
    summary_table.add_row("ready to submit:", f"{match_counts.get('matched', 0):,}")
    summary_table.add_row("ambiguous matches:", f"{match_counts.get('ambiguous', 0):,}")
    summary_table.add_row("no matches:", f"{match_counts.get('no_match', 0):,}")
    summary_table.add_row("unresolved metadata:", f"{match_counts.get('unresolved_metadata', 0):,}")
    console.print(summary_table)

    console.print("\n[bold]step 3/4:[/bold] validating listenbrainz token")
    submitter = ListenBrainzFeedbackSubmitter(token, dry_run=dry_run)
    if not submitter.validate_token():
        console.print("[red]invalid token. exiting.[/red]")
        sys.exit(1)

    console.print("\n[bold]step 4/4:[/bold] submitting favorites")
    if dry_run:
        console.print("[cyan]dry run mode - no feedback will be submitted[/cyan]")

    matched_count = match_counts.get("matched", 0)
    if matched_count == 0:
        console.print("[yellow]no favorites were matched confidently enough to submit[/yellow]")
        sys.exit(0)

    if not dry_run and not yes:
        if not click.confirm(f"\nsubmit feedback for {matched_count:,} favorites to listenbrainz?"):
            console.print("[yellow]cancelled by user[/yellow]")
            sys.exit(0)

    try:
        successful, failed = submitter.submit_feedback(favorites)

        console.print("\n[bold green]✓ favorites import complete![/bold green]")
        results_table = Table(show_header=False, box=None)
        results_table.add_row("successfully submitted:", f"[green]{successful:,}[/green]")
        if failed > 0:
            results_table.add_row("failed:", f"[red]{failed:,}[/red]")
        if match_counts.get("ambiguous", 0) > 0:
            results_table.add_row("skipped ambiguous:", f"[yellow]{match_counts['ambiguous']:,}[/yellow]")
        if match_counts.get("no_match", 0) > 0:
            results_table.add_row("skipped no match:", f"[yellow]{match_counts['no_match']:,}[/yellow]")
        if match_counts.get("unresolved_metadata", 0) > 0:
            results_table.add_row(
                "skipped unresolved metadata:",
                f"[yellow]{match_counts['unresolved_metadata']:,}[/yellow]",
            )
        console.print(results_table)

    except KeyboardInterrupt:
        console.print("\n[yellow]interrupted by user[/yellow]")
        sys.exit(1)
    except Exception as e:
        console.print(f"\n[red]error during feedback submission: {e}[/red]")
        sys.exit(1)


if __name__ == "__main__":
    cli()
