"""One server per data folder: an OS lock on <data_dir>/wizsat.lock (#498, ADR 0017).

A server that starts marks the jobs it finds "running" as interrupted, which is
right only when no other server uses the same database. The server holds this
lock for its whole life; the OS drops it when the process ends, also on a crash,
so a dead server never leaves a stale lock.
"""

from __future__ import annotations

import errno
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

log = logging.getLogger(__name__)

LOCK_NAME = "wizsat.lock"
# Windows cannot read a locked byte range, so the lock covers one byte far past
# the address text that a second start reads. POSIX locks the whole file with
# flock, which does not stop reads.
_WINDOWS_LOCK_OFFSET = 1 << 20
# A second start's probe holds the lock for an instant, and Windows frees the
# lock of a killed process a moment after it ends: a server retries this long.
_LOCK_PATIENCE_S = 1.0

# sys.platform, not os.name: mypy follows it, and checks only the half of its own platform.
if sys.platform == "win32":
    import msvcrt

    def _try_lock(file: BinaryIO) -> bool:
        file.seek(_WINDOWS_LOCK_OFFSET)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(file: BinaryIO) -> None:
        file.seek(_WINDOWS_LOCK_OFFSET)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(file: BinaryIO) -> bool:
        # flock, not fcntl/lockf: a record lock is dropped when the process
        # closes any descriptor of the file, a probe in the same process included.
        try:
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(file: BinaryIO) -> None:
        fcntl.flock(file.fileno(), fcntl.LOCK_UN)


class DataFolderBusy(RuntimeError):
    """Another process holds the lock of the data folder."""

    def __init__(self, data_dir: Path, address: str):
        self.address = address
        where = f"at {address}" if address else f"on the data folder {data_dir}"
        super().__init__(
            f"WizSAT already runs {where}. Stop it first, or set WIZSAT_DATA_DIR to another folder."
        )


def _open(data_dir: Path) -> BinaryIO:
    # "a+b" creates the file and keeps the holder's address: a probe must not erase it.
    # Unbuffered: a buffer keeps the bytes of a write that failed, and close() would fail on them again (#741).
    return open(data_dir / LOCK_NAME, "a+b", buffering=0)


def _read_address(file: BinaryIO) -> str:
    file.seek(0)
    return file.read(4096).decode("utf-8", "replace").strip()


@contextmanager
def holding(data_dir: Path, address: str) -> Iterator[None]:
    """Hold the lock of data_dir and publish address, or raise DataFolderBusy."""

    file = _open(data_dir)
    try:
        deadline = time.monotonic() + _LOCK_PATIENCE_S
        while not _try_lock(file):
            if time.monotonic() >= deadline:
                raise DataFolderBusy(data_dir, _read_address(file))
            time.sleep(0.05)
        try:
            try:
                # A previous holder's address may still be there.
                file.truncate(0)
                text = address.encode("utf-8")
                if file.write(text) < len(text):
                    # An unbuffered write can store a part only, and a cut address is a wrong one.
                    file.truncate(0)
                    raise OSError(errno.ENOSPC, "only a part of it fitted")
            except OSError as exc:
                # A full disk. The lock is held, and a second start can do without the address (#741).
                log.warning(
                    "The address of this server could not be written to %s, which may still name an earlier one: %s",
                    data_dir / LOCK_NAME, exc,
                )
            yield
        finally:
            _unlock(file)
    finally:
        file.close()


def running_server(data_dir: Path) -> str | None:
    """The address of the server that holds data_dir; "" when it gave none; None when no server holds it."""

    if not (data_dir / LOCK_NAME).is_file():
        return None
    with _open(data_dir) as file:
        if _try_lock(file):
            # A server that starts in this instant waits for it (_LOCK_PATIENCE_S).
            _unlock(file)
            return None
        return _read_address(file)
