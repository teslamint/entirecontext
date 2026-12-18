"""Database connection management."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

_GLOBAL_DB_DIR = Path.home() / ".entirecontext" / "db"
_GLOBAL_DB_PATH = _GLOBAL_DB_DIR / "ec.db"


class _ECConnection(sqlite3.Connection):
    """sqlite3.Connection subclass that supports ad-hoc instance attributes.

    The base ``sqlite3.Connection`` is a built-in C type without ``__dict__``,
    so attempting ``conn._ec_tx_depth = 1`` on a stock connection raises
    ``AttributeError``. Subclassing in pure Python adds the dict slot, which
    ``core.context.transaction`` relies on to track per-connection nesting.
    """


def _configure_connection(conn: sqlite3.Connection) -> None:
    conn.autocommit = True
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.row_factory = sqlite3.Row


class LinkedWorktreeDatabaseError(RuntimeError):
    """Raised when a caller asks for a DB rooted at a linked Git worktree.

    All linked worktrees share the main worktree's database; opening one at the
    worktree path would silently fork the project's memory.
    """


def db_path_for(project_root: str | Path) -> Path:
    """Return the per-repo database path under a canonical project root."""
    return Path(project_root) / ".entirecontext" / "db" / "local.db"


def get_db(repo_path: str | Path) -> sqlite3.Connection:
    """Get a connection to the per-repo database.

    ``repo_path`` must be the canonical project root; a linked worktree root
    raises ``LinkedWorktreeDatabaseError`` instead of creating a new DB there.
    """
    if (Path(repo_path) / ".git").is_file():
        from ..core.repo_roots import is_linked_worktree_root

        if is_linked_worktree_root(repo_path):
            raise LinkedWorktreeDatabaseError(
                f"{repo_path} is a linked Git worktree; open the database at its canonical project root instead"
            )
    db_path = db_path_for(repo_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), factory=_ECConnection)
    _configure_connection(conn)
    return conn


def get_global_db() -> sqlite3.Connection:
    """Get a connection to the global cross-repo index database."""
    _GLOBAL_DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(_GLOBAL_DB_PATH), factory=_ECConnection)
    _configure_connection(conn)
    return conn


def get_memory_db() -> sqlite3.Connection:
    """Get an in-memory database (for testing)."""
    conn = sqlite3.connect(":memory:", factory=_ECConnection, check_same_thread=False)
    _configure_connection(conn)
    return conn


def get_db_snapshot(path: str | Path) -> sqlite3.Connection:
    """Copy the database file at ``path`` into a new in-memory database.

    The file is opened with ``mode=ro``, so its contents do not change; SQLite
    can still create ``-wal`` and ``-shm`` files beside it. Migrations and other
    writes then apply to the in-memory copy only.

    Some files cannot be opened with ``mode=ro`` because SQLite would have to
    write first: a WAL database in a directory without write access cannot
    create its ``-shm`` file, and a hot rollback ``-journal`` needs recovery.
    The main file and any ``-wal`` and ``-journal`` files are then copied into a
    private temporary directory, and SQLite opens that copy normally, so it
    replays the WAL or rolls back the journal there. The copy takes no lock, so
    a source file that changes during the copy raises an error.

    A file that another process holds locked raises an error after
    ``_SNAPSHOT_BUSY_TIMEOUT`` seconds instead of waiting.
    """
    resolved = Path(path).resolve()
    snapshot = sqlite3.connect(":memory:", factory=_ECConnection)
    try:
        try:
            _backup_from(f"{resolved.as_uri()}?mode=ro", snapshot)
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode not in _NEEDS_WRITE_ERRORS:
                raise
            _backup_from_private_copy(resolved, snapshot)
    except BaseException:
        snapshot.close()
        raise
    _configure_connection(snapshot)
    return snapshot


_SNAPSHOT_BUSY_TIMEOUT = 5.0
# SQLITE_CANTOPEN: a WAL file with a -wal file present, in a directory without write access.
_NEEDS_WRITE_ERRORS = frozenset(
    {sqlite3.SQLITE_READONLY_DIRECTORY, sqlite3.SQLITE_READONLY_ROLLBACK, sqlite3.SQLITE_CANTOPEN}
)
_SIDE_FILES = ("", "-wal", "-journal")


def _source_identity(path: Path) -> tuple[tuple[int, int, int, int] | None, ...]:
    identity: list[tuple[int, int, int, int] | None] = []
    for suffix in _SIDE_FILES:
        try:
            st = os.stat(f"{path}{suffix}")
        except FileNotFoundError:
            identity.append(None)
        else:
            identity.append((st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns))
    return tuple(identity)


def _backup_from_private_copy(path: Path, target: sqlite3.Connection) -> None:
    before = _source_identity(path)
    with tempfile.TemporaryDirectory(prefix="ec-snapshot-") as tmp:
        copy = Path(tmp) / path.name
        try:
            for suffix, present in zip(_SIDE_FILES, before):
                if present is not None:
                    shutil.copyfile(f"{path}{suffix}", f"{copy}{suffix}")
            changed = _source_identity(path) != before
        except FileNotFoundError:
            changed = True
        if changed:
            raise sqlite3.OperationalError(
                f"{path} changed while it was copied; measure a copy that is not being written"
            )
        _backup_from(copy.as_uri(), target)


def _backup_from(uri: str, target: sqlite3.Connection) -> None:
    source = sqlite3.connect(uri, uri=True, timeout=_SNAPSHOT_BUSY_TIMEOUT)
    try:
        # backup() retries a busy source without a limit; a read transaction fails after the busy timeout instead.
        source.execute("BEGIN")
        source.execute("SELECT count(*) FROM sqlite_schema").fetchone()
        source.backup(target)
    finally:
        source.close()
