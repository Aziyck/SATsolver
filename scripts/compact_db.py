"""
Shrink WizSAT's database file to what it still stores.

SQLite keeps the space of deleted jobs inside the file, so output/wizsat.db
never gets smaller on its own (#259). Restart numbering on the Jobs page
compacts it already; this script does the same at any other time, for
example after deleting a few large jobs. Only the file's layout changes:
every remaining job, row and stored CNF feature stays, and an older WizSAT
reads the result unchanged.

Stop the server first: the script refuses, and changes nothing, while a
server has the database open.

    python scripts/compact_db.py                 # the database of WIZSAT_DATA_DIR (default output/)
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sat_web.config import Settings  # noqa: E402
from sat_web.store import vacuum  # noqa: E402


def size_on_disk(path: Path) -> int:
    """The database file with its WAL companions (-wal, -shm), in bytes."""
    parts = (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm"))
    return sum(part.stat().st_size for part in parts if part.is_file())


def main() -> None:
    path = Settings().db_path
    if not path.is_file():
        sys.exit(f"No database at {path}. Set WIZSAT_DATA_DIR to the folder that holds wizsat.db.")
    before = size_on_disk(path)
    try:
        # mode=rw: never create a database that is not there.
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=0)
    except sqlite3.Error as exc:
        sys.exit(f"Could not open {path}: {exc}")
    try:
        # A running server holds the exclusive lock itself (ADR 0027), and any other program that
        # has read the file holds a shared one, so this lock is refused while either has it open. In EXCLUSIVE
        # locking mode the lock is then kept until close, so no server can open it meanwhile.
        db.execute("PRAGMA locking_mode=EXCLUSIVE")
        try:
            db.execute("BEGIN EXCLUSIVE")
            db.execute("COMMIT")
        except sqlite3.OperationalError as exc:
            sys.exit(f"Could not lock {path} ({exc}): a WizSAT server, or another program, has it open. Stop the server first, then run this again.")
        vacuum(db)
    except sqlite3.DatabaseError as exc:
        sys.exit(f"Could not compact {path}: {exc}")
    finally:
        db.close()
    after = size_on_disk(path)
    print(path)
    print(f"before: {before:,} bytes ({before / 2**20:.1f} MB)")
    print(f"after: {after:,} bytes ({after / 2**20:.1f} MB)")


if __name__ == "__main__":
    main()
