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
) -> None:
    """Check the stable gate from database rows. Exits 1 when any threshold fails, 2 on a usage error."""
    from ..core.maturity import verify_stable, write_stable_evidence
    from ..core.project import find_project_root, get_project
    from ..db import check_and_migrate, db_path_for, get_db

    repo_path = repo or find_project_root()
    if not repo_path:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(2)
    # Check for the database file first: opening a missing one would create an empty database.
    if not db_path_for(repo_path).is_file() or not get_project(repo_path):
        console.print(f"[red]No EntireContext project at {repo_path}. Run 'ec init' there first.[/red]")
        raise typer.Exit(2)
    out = Path(evidence_out)
    if out.exists() or out.is_symlink():
        console.print(f"[red]{evidence_out} already exists; choose a new path for the evidence file.[/red]")
        raise typer.Exit(2)

    conn = get_db(repo_path)
    try:
        check_and_migrate(conn)
        result = verify_stable(conn, since=since, repo_path=repo_path)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(2)
    finally:
        conn.close()

    try:
        write_stable_evidence(result, out)
    except FileExistsError:
        console.print(f"[red]{evidence_out} already exists; choose a new path for the evidence file.[/red]")
        raise typer.Exit(2)
    console.print(f"Stable gate passed: {result['passed']}")
    console.print(f"Qualifying sessions: {result['observed']['automatic_sessions']}")
    for failure in result["failures"]:
        console.print(f"- {failure}", markup=False, highlight=False)
    if not result["passed"]:
        raise typer.Exit(1)


def register(app: typer.Typer) -> None:
    app.add_typer(maturity_app, name="maturity")
