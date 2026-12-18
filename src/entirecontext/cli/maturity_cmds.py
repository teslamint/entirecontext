"""Stable-gate verification commands."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console

console = Console()
maturity_app = typer.Typer(help="Stable-status graduation checks")


@maturity_app.command("verify-stable")
def verify_stable_cmd(
    since: str = typer.Option(..., "--since", help="Count only sessions started at or after this ISO timestamp"),
    evidence_out: str = typer.Option(
        ..., "--evidence-out", help="New file for the stable-gate/v1 evidence JSON; an existing path is refused"
    ),
    repo: Optional[str] = typer.Option(None, "--repo", help="Project root (default: current repository)"),
    db: Optional[str] = typer.Option(
        None,
        "--db",
        help="Measure this database file read-only, for example a backup copy, instead of a project. "
        "The result does not count for the stable gate.",
    ),
) -> None:
    """Check the stable gate from database rows. Exits 1 when any threshold fails, 2 on a usage error."""
    import sqlite3

    from ..core.maturity import verify_stable, write_stable_evidence
    from ..core.project import find_project_root, get_project
    from ..db import check_and_migrate, db_path_for, get_current_version, get_db, get_db_snapshot

    if db is not None and repo is not None:
        console.print("[red]Use --repo or --db, not both.[/red]")
        raise typer.Exit(2)
    out = Path(evidence_out)
    if out.exists() or out.is_symlink():
        console.print(f"[red]{evidence_out} already exists; choose a new path for the evidence file.[/red]")
        raise typer.Exit(2)

    repo_path = None
    database_file = None
    if db is not None:
        try:
            # Resolve once: the evidence names the file that was read, even if a symlink moves afterwards.
            database_file = str(Path(db).resolve())
            conn = get_db_snapshot(database_file)
        except (sqlite3.DatabaseError, OSError) as exc:
            console.print(f"[red]Cannot read {db} as a database: {exc}[/red]")
            raise typer.Exit(2)
    else:
        repo_path = repo or find_project_root()
        if not repo_path:
            console.print("[red]Not in a git repository.[/red]")
            raise typer.Exit(2)
        # Check for the database file first: opening a missing one would create an empty database.
        if not db_path_for(repo_path).is_file() or not get_project(repo_path):
            console.print(f"[red]No EntireContext project at {repo_path}. Run 'ec init' there first.[/red]")
            raise typer.Exit(2)
        conn = get_db(repo_path)
    try:
        # An empty or foreign file has no schema_version; migrating it would build an empty database.
        if db is not None and get_current_version(conn) == 0:
            console.print(f"[red]{db} is not an EntireContext database.[/red]")
            raise typer.Exit(2)
        check_and_migrate(conn)
        result = verify_stable(conn, since=since, repo_path=repo_path)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(2)
    finally:
        conn.close()

    # A file measurement names its source, so its evidence cannot pass as a project's gate result.
    result["database_file"] = database_file
    try:
        write_stable_evidence(result, out)
    except FileExistsError:
        console.print(f"[red]{evidence_out} already exists; choose a new path for the evidence file.[/red]")
        raise typer.Exit(2)
    if db is not None:
        console.print(f"Thresholds met: {result['passed']} (a file measurement; it does not count for the stable gate)")
    else:
        console.print(f"Stable gate passed: {result['passed']}")
    console.print(f"Qualifying sessions: {result['observed']['automatic_sessions']}")
    for failure in result["failures"]:
        console.print(f"- {failure}", markup=False, highlight=False)
    if not result["passed"]:
        raise typer.Exit(1)


def register(app: typer.Typer) -> None:
    app.add_typer(maturity_app, name="maturity")
