"""SQLite storage: the map (one complete recording) and the history of past runs."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from testscope import __version__
from testscope.model import (
    Baseline,
    CannotSelect,
    ClassKey,
    FullReason,
    Snapshot,
    TestRecord,
    TestScopeError,
)

SCHEMA_VERSION = "1"
MAP_NAME = "map.db"
HISTORY_NAME = "history.db"
HISTORY_LIMIT = 200

_MAP_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE input_file (path TEXT PRIMARY KEY, sha256 TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE class_file (
  id INTEGER PRIMARY KEY,
  origin TEXT NOT NULL CHECK (origin IN ('main', 'test')),
  name TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  UNIQUE (origin, name)
);
CREATE TABLE test_class (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  tests_run INTEGER NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('passed', 'failed')),
  stable INTEGER NOT NULL CHECK (stable IN (0, 1)),
  scans_classpath INTEGER NOT NULL CHECK (scans_classpath IN (0, 1)),
  duration_ms INTEGER NOT NULL
);
CREATE TABLE test_loads (
  test_id INTEGER NOT NULL REFERENCES test_class (id) ON DELETE CASCADE,
  class_id INTEGER NOT NULL REFERENCES class_file (id),
  PRIMARY KEY (test_id, class_id)
) WITHOUT ROWID;
CREATE INDEX idx_loads_class ON test_loads (class_id);
"""

_HISTORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS run (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL,
  command TEXT NOT NULL,
  commit_sha TEXT NOT NULL,
  decision TEXT NOT NULL,
  selected INTEGER,
  total INTEGER,
  exit_code INTEGER NOT NULL,
  analysis_ms INTEGER NOT NULL,
  test_ms INTEGER NOT NULL,
  report TEXT NOT NULL
);
"""


def save_map(folder: Path, baseline: Baseline) -> None:
    """Write a new map next to the old one, then swap them in one step.

    If anything fails before the swap, the old map stays as it was.
    """
    target = folder / MAP_NAME
    temporary = folder / f"{MAP_NAME}.new"
    temporary.unlink(missing_ok=True)
    try:
        with contextlib.closing(sqlite3.connect(temporary)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.executescript(_MAP_SCHEMA)
            _insert(db, baseline)
        _load(temporary)  # read it back before trusting it
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def _insert(db: sqlite3.Connection, baseline: Baseline) -> None:
    snapshot = baseline.snapshot
    db.executemany("INSERT INTO input_file VALUES (?, ?)", snapshot.inputs.items())
    ids: dict[ClassKey, int] = {}
    for number, (key, digest) in enumerate(sorted(snapshot.classes.items()), 1):
        ids[key] = number
        db.execute("INSERT INTO class_file VALUES (?, ?, ?, ?)", (number, *key, digest))
    loads = 0
    for number, record in enumerate(baseline.records, 1):
        outcome = "passed" if record.passed else "failed"
        flags = (int(record.stable), int(record.scans_classpath), record.duration_ms)
        row = (number, record.name, record.tests_run, outcome, *flags)
        db.execute("INSERT INTO test_class VALUES (?, ?, ?, ?, ?, ?, ?)", row)
        pairs = [(number, ids[key]) for key in sorted(record.loads)]
        db.executemany("INSERT INTO test_loads VALUES (?, ?)", pairs)
        loads += len(pairs)
    meta = {
        "schema_version": SCHEMA_VERSION,
        "tool_version": __version__,
        "created_at": baseline.created_at,
        "commit_sha": baseline.commit_sha,
        "dirty": str(int(baseline.dirty)),
        "env": json.dumps(snapshot.env),
        "classpath": json.dumps(snapshot.classpath),
        "row_counts": json.dumps(_expected_counts(baseline, loads)),
        "complete": "1",
    }
    db.executemany("INSERT INTO meta VALUES (?, ?)", meta.items())


def _expected_counts(baseline: Baseline, loads: int) -> dict[str, int]:
    return {
        "input_file": len(baseline.snapshot.inputs),
        "class_file": len(baseline.snapshot.classes),
        "test_class": len(baseline.records),
        "test_loads": loads,
    }


def load_map(folder: Path) -> Baseline:
    """Read the map, or raise CannotSelect with R01, R02 or R03."""
    path = folder / MAP_NAME
    if not path.is_file():
        detail = "Nothing is recorded yet; run 'testscope record'"
        raise CannotSelect(FullReason.NO_MAP, detail)
    return _load(path)


def _load(path: Path) -> Baseline:
    try:
        with contextlib.closing(_open_read_only(path)) as db:
            return _read(db)
    except (sqlite3.Error, ValueError, KeyError, TypeError) as error:
        detail = f"The map is damaged ({error}); run 'testscope record' again"
        raise CannotSelect(FullReason.MAP_INVALID, detail) from error


def _open_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _only_tables(db: sqlite3.Connection) -> None:
    """Our files hold no views or triggers. In a foreign file they could loop for ever."""
    query = "SELECT count(*) FROM sqlite_master WHERE type NOT IN ('table', 'index')"
    if db.execute(query).fetchone() != (0,):
        raise sqlite3.DatabaseError("unexpected content")


def _read(db: sqlite3.Connection) -> Baseline:
    _only_tables(db)
    meta = dict(db.execute("SELECT key, value FROM meta"))
    versions = (meta.get("schema_version"), meta.get("tool_version"))
    if versions != (SCHEMA_VERSION, __version__):
        detail = "The map was made by another TestScope version; run 'testscope record' again"
        raise CannotSelect(FullReason.VERSION_MISMATCH, detail)
    if meta.get("complete") != "1":
        raise ValueError("recording did not finish")
    if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
        raise ValueError("integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("broken references")
    for table, expected in json.loads(meta["row_counts"]).items():
        if table not in ("input_file", "class_file", "test_class", "test_loads"):
            raise ValueError("unknown table")
        (actual,) = db.execute(f"SELECT count(*) FROM {table}").fetchone()  # noqa: S608
        if actual != expected:
            raise ValueError(f"{table} has {actual} rows instead of {expected}")

    classes: dict[ClassKey, str] = {}
    keys: dict[int, ClassKey] = {}
    for number, origin, name, digest in db.execute("SELECT * FROM class_file"):
        keys[number] = (origin, name)
        classes[(origin, name)] = digest
    loads: dict[int, set[ClassKey]] = {}
    for test, number in db.execute("SELECT test_id, class_id FROM test_loads"):
        loads.setdefault(test, set()).add(keys[number])
    records = tuple(
        TestRecord(
            name=name,
            loads=frozenset(loads[number]),  # KeyError if a test has no dependencies at all
            tests_run=tests,
            passed=outcome == "passed",
            stable=bool(stable),
            scans_classpath=bool(scans),
            duration_ms=duration,
        )
        for number, name, tests, outcome, stable, scans, duration in db.execute(
            "SELECT * FROM test_class ORDER BY name"
        )
    )
    snapshot = Snapshot(
        env=json.loads(meta["env"]),
        classpath=tuple((name, digest) for name, digest in json.loads(meta["classpath"])),
        inputs=dict(db.execute("SELECT path, sha256 FROM input_file")),
        classes=classes,
    )
    return Baseline(snapshot, records, meta["created_at"], meta["commit_sha"], meta["dirty"] == "1")


@contextlib.contextmanager
def _history(folder: Path) -> Iterator[sqlite3.Connection]:
    try:
        with contextlib.closing(sqlite3.connect(folder / HISTORY_NAME)) as db, db:
            _only_tables(db)
            db.row_factory = sqlite3.Row
            db.executescript(_HISTORY_SCHEMA)
            yield db
    except sqlite3.Error as error:
        raise TestScopeError(f"History is not available: {error}") from error


def add_history(folder: Path, row: dict[str, Any], report: dict[str, Any]) -> int:
    """Store one run and drop the oldest ones beyond the limit. Returns its number."""
    columns = (
        "started_at",
        "command",
        "commit_sha",
        "decision",
        "selected",
        "total",
        "exit_code",
        "analysis_ms",
        "test_ms",
    )
    values = [row[column] for column in columns]
    with _history(folder) as db:
        cursor = db.execute(
            f"INSERT INTO run ({', '.join(columns)}, report)"  # noqa: S608 - fixed names
            f" VALUES ({', '.join('?' * (len(columns) + 1))})",
            [*values, json.dumps(report)],
        )
        number = int(cursor.lastrowid or 0)
        db.execute("DELETE FROM run WHERE id <= ?", (number - HISTORY_LIMIT,))
    return number


def list_history(folder: Path, limit: int) -> list[dict[str, Any]]:
    if not (folder / HISTORY_NAME).is_file():
        return []
    with _history(folder) as db:
        rows = db.execute("SELECT * FROM run ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{key: row[key] for key in row.keys() if key != "report"} for row in rows]  # noqa: SIM118


def get_history(folder: Path, number: int) -> dict[str, Any]:
    if (folder / HISTORY_NAME).is_file():
        with _history(folder) as db:
            row = db.execute("SELECT report FROM run WHERE id = ?", (number,)).fetchone()
        if row is not None:
            report: dict[str, Any] = json.loads(row["report"])
            return report
    raise TestScopeError(f"There is no run number {number} in the history")
