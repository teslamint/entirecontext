# 28. Stable Gate Counts Project Runs Only

Date: 2026-12-18

## Status

Accepted

Refines the promotion rule in [ADR 0026](0026-stable-gate-provenance-and-adjudication.md). The other decisions of ADR 0026 do not change.

## Context

ADR 0026 keeps the README badge and the `pyproject.toml` classifier alpha until `ec maturity verify-stable` exits 0.

`ec maturity verify-stable --db FILE` measures a database file read-only, for example a backup copy. The caller selects the file, so it can be a backup of another project or of an earlier state. A `--db` run uses the same exit codes as a project run, so it exits 0 when the file meets every threshold. Its evidence has `repo_head` set to `null` and `database_file` set to the file's path, and the command prints `Thresholds met:` instead of `Stable gate passed:`.

So the ADR 0026 rule, read alone, lets a `--db` exit 0 authorize the promotion.

## Decision

Only a project run counts for the stable gate. A project run is `ec maturity verify-stable` without `--db`, on the registered project. Its `stable-gate/v1` evidence has `database_file` set to `null` and `repo_head` set to the measured commit. The badge and the classifier change only after such a run exits 0.

Rejected options:

- Give a `--db` run that meets every threshold a non-zero exit. Scripts then cannot tell "thresholds met" from "thresholds failed" without parsing the evidence, and exit 1 already means a failed threshold.
- Remove `--db`. A backup can then be measured only after its `projects` row is edited, and the command migrates the file it opens.

## Consequences

A maintainer who promotes the project must keep the evidence file of a project run, not only the exit status.

A `--db` measurement stays useful for checking a backup, but it is not release evidence.

EC decision: `47995ee2`.
