# 25. Exclude Plan Lifecycle Fields from the Evidence Plan Hash

Date: 2026-12-02

## Status

Accepted

## Context

[ADR 0013](0013-executable-plan-contracts.md) makes `scripts/validate_plan.py record` store a SHA-256 hash of the Plan in each `plan-check` evidence file. `validate` compares that hash with the current Plan. The hash covered the whole Plan text, frontmatter included.

The plan/v1 schema lets four frontmatter fields change after approval: `status`, `completed_by`, `superseded_by`, and `body_seal`. A retrospective sets `status: done` and `completed_by`. Each such edit failed `validate` with `Plan hash mismatch`. Recording again did not help when a check asserts the state before implementation. For example, the backend-call capture Plan checks that schema version 21 is current. That check fails after the change ships, so that Plan could not be marked `done`.

## Decision

The evidence Plan hash leaves out those four fields, and only in a leading `---` frontmatter block. A field line matches only in the form `name:` followed by a space or tab, or nothing. Every other byte of the Plan stays in the hash: the other frontmatter fields, the body, and any `status:` text in the body. The two evidence files whose Plans had frontmatter were migrated to the new hash, after a check that each stored hash equalled the old hash of the committed Plan. The evidence schema stays `plan-check/v1`.

Rejected options:

- Record the checks again after each lifecycle change. A check that asserts the state before implementation fails after the change ships.
- Exempt `done` Plans from `validate`. A finished Plan would then lose its evidence check.
- Leave out the whole frontmatter. A change to `title`, `type`, `origin`, or `execution` must still invalidate the evidence.

## Consequences

- Approval, completion, and supersession need no new recording.
- Any other edit to a Plan still makes its evidence stale.
- Evidence written before this change for a Plan with frontmatter needs the same migration. Both such files in the repository are migrated.
- This narrows the "exact Plan" binding in ADR 0013. The rest of ADR 0013 still applies.
