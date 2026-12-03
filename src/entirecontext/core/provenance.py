"""Origin of a context application or decision outcome row (schema v23).

Public CLI and MCP writes always record ``manual``. Each internal automatic path
passes one fixed value, so a caller's note text cannot claim automatic origin.
"""

from __future__ import annotations

from typing import Literal, cast, get_args

Provenance = Literal["manual", "session_end", "backfill", "system"]

VALID_PROVENANCE: tuple[str, ...] = get_args(Provenance)


def validate_provenance(value: str) -> Provenance:
    if value not in VALID_PROVENANCE:
        raise ValueError(f"Invalid provenance '{value}'. Must be one of: {', '.join(VALID_PROVENANCE)}")
    return cast(Provenance, value)
