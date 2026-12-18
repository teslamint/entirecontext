"""Database connection management."""

from __future__ import annotations

import os
import sqlite3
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

    A WAL database must create its ``-shm`` file to open read-only, which fails
    in a directory without write access: SQLite reports ``SQLITE_READONLY_DIRECTORY``,
    or ``SQLITE_CANTOPEN`` when a ``-wal`` file is present. With no ``-wal`` data,
    the main file holds every commit, so it is then read with ``immutable=1``.
    That read takes no lock, so the main file and the ``-wal`` file are checked
    again afterwards, and a change raises an error. With ``-wal`` data, the read
    would drop commits, so the error is raised instead. Every other error, such
    as a hot rollback journal that needs recovery, is raised as is:
    ``immutable=1`` would skip the recovery and read uncommitted pages.

    A file that another process holds locked raises an error after
    ``_SNAPSHOT_BUSY_TIMEOUT`` seconds instead of waiting.
    """
    resolved = Path(path).resolve()
    wal = Path(f"{resolved}-wal")
    snapshot = sqlite3.connect(":memory:", factory=_ECConnection)
    try:
        try:
            _backup_from(f"{resolved.as_uri()}?mode=ro", snapshot)
        except sqlite3.OperationalError as exc:
            if os.access(resolved.parent, os.W_OK) or exc.sqlite_errorcode not in _READ_ONLY_DIRECTORY_ERRORS:
                raise
            if _wal_size(wal):
                raise sqlite3.OperationalError(
                    f"{wal} holds commits that are not in the main file, and SQLite cannot read them "
                    "without write access to the directory; copy both files to a writable directory"
                ) from None
            before = (_file_identity(resolved), _wal_size(wal))
            _backup_from(f"{resolved.as_uri()}?mode=ro&immutable=1", snapshot)
            if (_file_identity(resolved), _wal_size(wal)) != before:
                raise sqlite3.OperationalError(
                    f"{resolved} changed while it was read without a lock; measure a copy that is not being written"
                ) from None
    except BaseException:
        snapshot.close()
        raise
    _configure_connection(snapshot)
    return snapshot


_SNAPSHOT_BUSY_TIMEOUT = 5.0
_READ_ONLY_DIRECTORY_ERRORS = frozenset({sqlite3.SQLITE_READONLY_DIRECTORY, sqlite3.SQLITE_CANTOPEN})


def _wal_size(wal: Path) -> int:
    try:
        return wal.stat().st_size
    except FileNotFoundError:
        return 0


def _file_identity(path: Path) -> tuple[int, int, int, int]:
    st = path.stat()
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def _backup_from(uri: str, target: sqlite3.Connection) -> None:
    source = sqlite3.connect(uri, uri=True, timeout=_SNAPSHOT_BUSY_TIMEOUT)
    try:
        # backup() retries a busy source without a limit; a read transaction fails after the busy timeout instead.
        source.execute("BEGIN")
        source.execute("SELECT count(*) FROM sqlite_schema").fetchone()
        source.backup(target)
    finally:
        source.close()
