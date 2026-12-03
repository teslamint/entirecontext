"""Checkpoint commands."""

from __future__ import annotations

from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table

console = Console()
checkpoint_app = typer.Typer(help="Checkpoint management")


@checkpoint_app.command("create")
def checkpoint_create(
    session: str | None = typer.Option(None, "--session", "-s", help="Session ID (auto-detect if omitted)"),
    message: str | None = typer.Option(None, "--message", "-m", help="Diff summary message"),
    snapshot: bool = typer.Option(False, "--snapshot", help="Capture git ls-files snapshot"),
    parent: str | None = typer.Option(None, "--parent", help="Parent checkpoint ID"),
):
    """Create a checkpoint at the current git state."""
    from ..core.checkpoint import create_checkpoint, list_checkpoints
    from ..core.git_utils import get_current_branch, get_current_commit, get_diff_stat, get_tracked_files_snapshot
    from ..core.project import get_repo_roots
    from ..core.session import get_current_session, get_session
    from ..core.llm import is_backend_call
    from ..db import get_db

    # An EC backend call owns no session; it must not attach a checkpoint to a user's session.
    if is_backend_call():
        console.print("[red]checkpoint create is not available inside an EC backend call.[/red]")
        raise typer.Exit(1)

    roots = get_repo_roots()
    if not roots:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(1)
    workspace_root = roots.workspace_root

    git_commit = get_current_commit(workspace_root)
    if not git_commit:
        console.print("[red]Could not determine current git commit.[/red]")
        raise typer.Exit(1)

    git_branch = get_current_branch(workspace_root)

    conn = get_db(roots.project_root)
    try:
        if session:
            sess = get_session(conn, session)
            if not sess:
                console.print(f"[red]Session not found:[/red] {session}")
                raise typer.Exit(1)
            session_id = session
        else:
            sess = get_current_session(conn, workspace_root=workspace_root)
            if not sess:
                console.print("[red]No active session found. Use --session to specify one.[/red]")
                raise typer.Exit(1)
            session_id = sess["id"]

        diff_summary = message
        if not diff_summary:
            prev_checkpoints = list_checkpoints(conn, session_id=session_id, limit=1)
            from_commit = prev_checkpoints[0]["git_commit_hash"] if prev_checkpoints else None
            diff_summary = get_diff_stat(workspace_root, from_commit=from_commit)

        files_snapshot = None
        if snapshot:
            files_snapshot = get_tracked_files_snapshot(workspace_root)

        cp = create_checkpoint(
            conn,
            session_id=session_id,
            git_commit_hash=git_commit,
            git_branch=git_branch,
            files_snapshot=files_snapshot,
            diff_summary=diff_summary,
            parent_checkpoint_id=parent,
        )
        try:
            from ..core.auto_assess import auto_assess_checkpoint

            assessment = auto_assess_checkpoint(conn, cp["id"], workspace_root, session_id)
            if assessment:
                console.print(f"  Verdict: {assessment['verdict']}")
        except Exception:
            pass
    finally:
        conn.close()

    console.print(f"[green]Checkpoint created:[/green] {cp['id'][:12]}")
    console.print(f"  Commit: {git_commit[:10]}")
    if git_branch:
        console.print(f"  Branch: {git_branch}")
    if diff_summary:
        console.print(f"  Summary: {diff_summary[:80]}")


@checkpoint_app.command("list")
def checkpoint_list(
    session: str | None = typer.Option(None, "--session", "-s", help="Filter by session ID"),
    limit: int = typer.Option(20, "--limit", "-n"),
    global_search: bool = typer.Option(False, "--global", "-g", help="List checkpoints across all registered repos"),
    repo: Optional[List[str]] = typer.Option(None, "--repo", "-r", help="Filter by repo name (repeatable)"),
):
    """List checkpoints."""
    is_cross_repo = global_search or repo

    if is_cross_repo:
        from ..core.cross_repo import cross_repo_checkpoints

        checkpoints, warnings = cross_repo_checkpoints(
            repos=repo, session_id=session, limit=limit, include_warnings=True
        )

        if not checkpoints:
            console.print("[dim]No checkpoints found.[/dim]")
            return

        table = Table(title=f"Checkpoints ({len(checkpoints)})")
        table.add_column("Repo", style="cyan", max_width=15)
        table.add_column("ID", style="dim", max_width=12)
        table.add_column("Commit", style="cyan", max_width=10)
        table.add_column("Branch")
        table.add_column("Created")
        table.add_column("Diff Summary", max_width=40)

        for cp in checkpoints:
            table.add_row(
                cp.get("repo_name", ""),
                cp["id"][:12],
                (cp.get("git_commit_hash") or "")[:10],
                cp.get("git_branch") or "",
                cp.get("created_at") or "",
                (cp.get("diff_summary") or "")[:40],
            )

        console.print(table)
        for w in warnings:
            console.print(f"[dim]{w}[/dim]")
        return

    from ..core.checkpoint import list_checkpoints
    from ..core.project import find_project_root
    from ..db import get_db

    repo_path = find_project_root()
    if not repo_path:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(1)

    conn = get_db(repo_path)
    try:
        checkpoints = list_checkpoints(conn, session_id=session, limit=limit)
    finally:
        conn.close()

    if not checkpoints:
        console.print("[dim]No checkpoints found.[/dim]")
        return

    table = Table(title=f"Checkpoints ({len(checkpoints)})")
    table.add_column("ID", style="dim", max_width=12)
    table.add_column("Commit", style="cyan", max_width=10)
    table.add_column("Branch")
    table.add_column("Created")
    table.add_column("Diff Summary", max_width=40)

    for cp in checkpoints:
        table.add_row(
            cp["id"][:12],
            (cp.get("git_commit_hash") or "")[:10],
            cp.get("git_branch") or "",
            cp.get("created_at") or "",
            (cp.get("diff_summary") or "")[:40],
        )

    console.print(table)


@checkpoint_app.command("show")
def checkpoint_show(
    checkpoint_id: str = typer.Argument(...),
    global_search: bool = typer.Option(False, "--global", "-g", help="Search across all registered repos"),
    repo: Optional[List[str]] = typer.Option(None, "--repo", "-r", help="Filter by repo name (repeatable)"),
):
    """Show checkpoint details."""
    is_cross_repo = global_search or repo

    if is_cross_repo:
        from ..core.cross_repo import cross_repo_rewind

        result, warnings = cross_repo_rewind(checkpoint_id, repos=repo, include_warnings=True)

        if not result:
            console.print(f"[red]Checkpoint not found:[/red] {checkpoint_id}")
            raise typer.Exit(1)

        cp = result
        console.print(f"\n[bold]Checkpoint:[/bold] {cp['id']}")
        console.print(f"  Repo: {cp.get('repo_name', '')}")
        console.print(f"  Commit: {cp.get('git_commit_hash', '')}")
        console.print(f"  Branch: {cp.get('git_branch') or 'N/A'}")
        console.print(f"  Created: {cp.get('created_at', '')}")
        if cp.get("diff_summary"):
            console.print(f"  Diff Summary: {cp['diff_summary']}")
        if cp.get("parent_checkpoint_id"):
            console.print(f"  Parent: {cp['parent_checkpoint_id'][:12]}")

        if cp.get("files_snapshot"):
            snapshot = cp["files_snapshot"]
            if isinstance(snapshot, dict):
                console.print(f"\n[bold]Files Snapshot ({len(snapshot)} files):[/bold]")
                for path in sorted(snapshot.keys())[:50]:
                    console.print(f"  {path}")
                if len(snapshot) > 50:
                    console.print(f"  ... and {len(snapshot) - 50} more")
            elif isinstance(snapshot, list):
                console.print(f"\n[bold]Files Snapshot ({len(snapshot)} files):[/bold]")
                for path in sorted(snapshot)[:50]:
                    console.print(f"  {path}")
                if len(snapshot) > 50:
                    console.print(f"  ... and {len(snapshot) - 50} more")

        for w in warnings:
            console.print(f"[dim]{w}[/dim]")
        return

    from ..core.checkpoint import get_checkpoint
    from ..core.project import find_project_root
    from ..core.session import get_session
    from ..db import get_db

    repo_path = find_project_root()
    if not repo_path:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(1)

    conn = get_db(repo_path)
    try:
        cp = get_checkpoint(conn, checkpoint_id)

        if not cp:
            console.print(f"[red]Checkpoint not found:[/red] {checkpoint_id}")
            raise typer.Exit(1)

        session = get_session(conn, cp["session_id"])
    finally:
        conn.close()

    console.print(f"\n[bold]Checkpoint:[/bold] {cp['id']}")
    console.print(f"  Commit: {cp.get('git_commit_hash', '')}")
    console.print(f"  Branch: {cp.get('git_branch') or 'N/A'}")
    console.print(f"  Created: {cp.get('created_at', '')}")
    if cp.get("diff_summary"):
        console.print(f"  Diff Summary: {cp['diff_summary']}")
    if cp.get("parent_checkpoint_id"):
        console.print(f"  Parent: {cp['parent_checkpoint_id'][:12]}")

    if session:
        console.print(f"\n[bold]Session:[/bold] {session['id'][:12]}")
        console.print(f"  Type: {session.get('session_type', '')}")
        if session.get("session_title"):
            console.print(f"  Title: {session['session_title']}")

    if cp.get("files_snapshot"):
        snapshot = cp["files_snapshot"]
        if isinstance(snapshot, dict):
            console.print(f"\n[bold]Files Snapshot ({len(snapshot)} files):[/bold]")
            for path in sorted(snapshot.keys())[:50]:
                console.print(f"  {path}")
            if len(snapshot) > 50:
                console.print(f"  ... and {len(snapshot) - 50} more")
        elif isinstance(snapshot, list):
            console.print(f"\n[bold]Files Snapshot ({len(snapshot)} files):[/bold]")
            for path in sorted(snapshot)[:50]:
                console.print(f"  {path}")
            if len(snapshot) > 50:
                console.print(f"  ... and {len(snapshot) - 50} more")


@checkpoint_app.command("diff")
def checkpoint_diff(
    id1: str = typer.Argument(...),
    id2: str = typer.Argument(...),
):
    """Diff between two checkpoints."""
    from ..core.checkpoint import diff_checkpoints
    from ..core.project import find_project_root
    from ..db import get_db

    repo_path = find_project_root()
    if not repo_path:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(1)

    conn = get_db(repo_path)
    try:
        result = diff_checkpoints(conn, id1, id2)
    finally:
        conn.close()

    if "error" in result:
        console.print(f"[red]{result['error']}[/red]")
        raise typer.Exit(1)

    cp1 = result["checkpoint_1"]
    cp2 = result["checkpoint_2"]
    console.print(
        f"\n[bold]Comparing:[/bold] {cp1['id'][:12]} ({cp1['commit'][:10]}) vs {cp2['id'][:12]} ({cp2['commit'][:10]})"
    )

    if result["added"]:
        console.print(f"\n[green]Added ({len(result['added'])}):[/green]")
        for f in result["added"]:
            console.print(f"  + {f}")

    if result["removed"]:
        console.print(f"\n[red]Removed ({len(result['removed'])}):[/red]")
        for f in result["removed"]:
            console.print(f"  - {f}")

    if result["modified"]:
        console.print(f"\n[yellow]Modified ({len(result['modified'])}):[/yellow]")
        for f in result["modified"]:
            console.print(f"  ~ {f}")

    if not result["added"] and not result["removed"] and not result["modified"]:
        console.print("\n[dim]No differences in files_snapshot.[/dim]")


@checkpoint_app.command("assess-accuracy")
def assess_accuracy():
    """Show verdict accuracy baseline from enrichment feedback."""
    from ..core.auto_assess import compute_verdict_accuracy
    from ..core.project import find_project_root, get_project
    from ..db import check_and_migrate, get_db

    repo_path = find_project_root()
    if not repo_path:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(1)

    project = get_project(repo_path)
    if not project:
        console.print("[yellow]Not initialized. Run 'ec init'.[/yellow]")
        raise typer.Exit(1)

    conn = get_db(repo_path)
    try:
        check_and_migrate(conn)
        result = compute_verdict_accuracy(conn)
    finally:
        conn.close()

    console.print("\n[bold]Verdict Accuracy Baseline[/bold]")
    console.print(f"  Rule-based assessments (pending enrichment): {result['total_rule_based']}")
    console.print(f"  Enriched assessments (with feedback): {result['total_enriched']}")

    if result["agreement_rate"] is not None:
        rate_pct = result["agreement_rate"] * 100
        console.print(f"  Agreement rate: {rate_pct:.1f}%")
    else:
        console.print("  Agreement rate: [dim]no data[/dim]")

    if result["per_verdict"]:
        table = Table(title="Per-Verdict Breakdown")
        table.add_column("Verdict")
        table.add_column("Agree", justify="right")
        table.add_column("Disagree", justify="right")
        for verdict, counts in sorted(result["per_verdict"].items()):
            table.add_row(verdict, str(counts["agree"]), str(counts["disagree"]))
        console.print(table)

    console.print(f"  Independent adjudications: {result['independent_adjudications']}")
    if result["independent_agreement_rate"] is not None:
        console.print(f"  Independent agreement rate: {result['independent_agreement_rate'] * 100:.1f}%")
    if result["independent_per_verdict"]:
        table = Table(title="Independent Adjudications by Rule Verdict")
        table.add_column("Verdict")
        table.add_column("Agree", justify="right")
        table.add_column("Disagree", justify="right")
        for verdict, counts in sorted(result["independent_per_verdict"].items()):
            table.add_row(verdict, str(counts["agree"]), str(counts["disagree"]))
        console.print(table)


def _open_initialized_db():
    from ..core.project import find_project_root, get_project
    from ..db import check_and_migrate, get_db

    repo_path = find_project_root()
    if not repo_path:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(1)
    if not get_project(repo_path):
        console.print("[yellow]Not initialized. Run 'ec init'.[/yellow]")
        raise typer.Exit(1)
    conn = get_db(repo_path)
    check_and_migrate(conn)
    return conn


@checkpoint_app.command("verdict-sample")
def verdict_sample(
    size: int = typer.Option(30, "--size", help="Number of assessments to sample"),
    seed: int = typer.Option(..., "--seed", help="Random seed; the same seed and pool give the same sample"),
):
    """Draw a blinded sample of rule-based assessments for independent adjudication."""
    from ..core.verdict_adjudication import create_verdict_sample

    conn = _open_initialized_db()
    try:
        sample = create_verdict_sample(conn, size=size, seed=seed)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    finally:
        conn.close()

    console.print(f"Sample ID: {sample['sample_id']}", markup=False, highlight=False)
    for index, item in enumerate(sample["items"], start=1):
        console.print(f"\n[{index}] {item['assessment_id']}", markup=False, highlight=False)
        console.print(f"  Summary: {item['impact_summary'] or ''}", markup=False, highlight=False)
        console.print(f"  Diff: {item['diff_summary'] or ''}", markup=False, highlight=False)


@checkpoint_app.command("verdict-adjudicate")
def verdict_adjudicate(
    sample_id: str = typer.Argument(..., help="Sample ID from 'ec checkpoint verdict-sample'"),
    assessment_id: str = typer.Argument(..., help="Assessment ID listed in the sample"),
    verdict: str = typer.Argument(..., help="expand|narrow|neutral"),
    kind: str = typer.Option(..., "--kind", help="human|model"),
    adjudicator: str = typer.Option(..., "--adjudicator", help="Who made the verdict (person or model ID)"),
    rubric_version: str = typer.Option(..., "--rubric-version", help="Version of the rubric used"),
):
    """Record one blinded verdict for an assessment in a stored sample."""
    from ..core.verdict_adjudication import record_verdict_adjudication

    conn = _open_initialized_db()
    try:
        record_verdict_adjudication(
            conn,
            sample_id=sample_id,
            assessment_id=assessment_id,
            verdict=verdict,
            kind=kind,
            adjudicator_id=adjudicator,
            rubric_version=rubric_version,
        )
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    finally:
        conn.close()
    console.print(f"Recorded adjudication for {assessment_id}.", markup=False, highlight=False)


def register(app: typer.Typer) -> None:
    app.add_typer(checkpoint_app, name="checkpoint")
