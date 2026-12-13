"""Configuration shared by the local pipeline, tests and the Glue job."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT_DIR = PROJECT_ROOT / "data" / "raw"
DEFAULT_WAREHOUSE = PROJECT_ROOT / "data" / "warehouse"
SQL_DIR = PROJECT_ROOT / "sql"

DEFAULT_ROWS = 24_000
DEFAULT_SEED = 42
DEFAULT_MASTER = "local[*]"

# The synthetic window is deliberately fixed so tests and reports are repeatable.
DATASET_START = date(2026, 8, 1)
DATASET_END = date(2026, 11, 30)
DEFAULT_AS_OF = date(2026, 12, 1)


@dataclass(frozen=True)
class RunConfig:
    """Inputs for one full-refresh lakehouse run."""

    input_dir: Path = DEFAULT_INPUT_DIR
    warehouse: Path = DEFAULT_WAREHOUSE
    rows: int = DEFAULT_ROWS
    seed: int = DEFAULT_SEED
    as_of: date = DEFAULT_AS_OF
    master: str = DEFAULT_MASTER
    ingest_date: date = field(default_factory=date.today)

    def __post_init__(self) -> None:
        object.__setattr__(self, "input_dir", Path(self.input_dir))
        object.__setattr__(self, "warehouse", Path(self.warehouse))
        if self.rows < 1:
            raise ValueError("rows must be positive")
        if self.seed < 0:
            raise ValueError("seed must be non-negative")
        if not isinstance(self.as_of, date) or not isinstance(self.ingest_date, date):
            raise TypeError("as_of and ingest_date must be datetime.date values")
