"""parser for apple music play activity csv files."""

from datetime import datetime
from pathlib import Path
from typing import Iterator

import pandas as pd
from rich.console import Console

console = Console()


class AppleMusicParser:
    """parser for apple music play activity csv."""

    def __init__(self, csv_path: str | Path):
        """initialize parser with csv file path.

        args:
            csv_path: path to apple music play activity csv file
        """
        self.csv_path = Path(csv_path)
        if not self.csv_path.exists():
            raise FileNotFoundError(f"csv file not found: {csv_path}")

    def parse(self) -> pd.DataFrame:
        """parse the csv file and return a dataframe.

        returns:
            dataframe containing all play activity records
        """
        console.print(f"[cyan]parsing csv file:[/cyan] {self.csv_path}")

        # read csv with pandas
        df = pd.read_csv(self.csv_path)

        console.print(f"[green]loaded {len(df)} records[/green]")

        return df

    def parse_lazy(self, chunk_size: int = 1000) -> Iterator[pd.DataFrame]:
        """lazily parse the csv file in chunks.

        args:
            chunk_size: number of rows per chunk

        yields:
            dataframe chunks
        """
        console.print(f"[cyan]parsing csv file in chunks:[/cyan] {self.csv_path}")

        for chunk in pd.read_csv(self.csv_path, chunksize=chunk_size):
            yield chunk

    @staticmethod
    def parse_timestamp(timestamp_str: str) -> datetime:
        """parse iso timestamp string to datetime.

        args:
            timestamp_str: iso format timestamp string

        returns:
            datetime object
        """
        # apple music timestamps are in iso format: 2025-03-11T00:40:20.139Z
        return datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
