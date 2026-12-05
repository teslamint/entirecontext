"""Database schema definitions for EntireContext."""

SCHEMA_VERSION = 24

# Minimum SQLite version required (for JSON functions)
MIN_SQLITE_VERSION = "3.38.0"

TABLES = {
    "schema_version": """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT DEFAULT (datetime('now')),
    description TEXT
);
""",
    "projects": """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    repo_path TEXT NOT NULL UNIQUE,
    remote_url TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    config TEXT,
    git_common_dir TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_projects_git_common_dir ON projects(git_common_dir) WHERE git_common_dir IS NOT NULL;
""",
    "agents": """
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    parent_agent_id TEXT,
    agent_type TEXT NOT NULL,
    role TEXT,
    name TEXT,
    spawn_context TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (parent_agent_id) REFERENCES agents(id)
);
CREATE INDEX IF NOT EXISTS idx_agents_parent ON agents(parent_agent_id);
CREATE INDEX IF NOT EXISTS idx_agents_type ON agents(agent_type);
""",
    "sessions": """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    agent_id TEXT,
    session_type TEXT NOT NULL,
    workspace_path TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    last_activity_at TEXT NOT NULL,
    session_title TEXT,
    session_summary TEXT,
    summary_updated_at TEXT,
    total_turns INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    metadata TEXT,
    workspace_root TEXT,
    worktree_git_dir TEXT,
    git_branch TEXT,
    backend_call INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (project_id) REFERENCES projects(id),
    FOREIGN KEY (agent_id) REFERENCES agents(id)
);
CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_id);
CREATE INDEX IF NOT EXISTS idx_sessions_agent ON sessions(agent_id);
CREATE INDEX IF NOT EXISTS idx_sessions_activity ON sessions(last_activity_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_workspace ON sessions(project_id, workspace_root);
""",
    "turns": """
CREATE TABLE IF NOT EXISTS turns (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    turn_number INTEGER NOT NULL,
    user_message TEXT,
    assistant_summary TEXT,
    turn_status TEXT,
    model_name TEXT,
    git_commit_hash TEXT,
    files_touched TEXT,
    tools_used TEXT,
    files_modified TEXT,
    content_hash TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    consolidated_at TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    UNIQUE(session_id, turn_number),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id);
CREATE INDEX IF NOT EXISTS idx_turns_timestamp ON turns(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_turns_commit ON turns(git_commit_hash);
CREATE INDEX IF NOT EXISTS idx_turns_consolidated ON turns(consolidated_at);
""",
    "turn_content": """
CREATE TABLE IF NOT EXISTS turn_content (
    turn_id TEXT PRIMARY KEY,
    content_path TEXT NOT NULL,
    content_size INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    FOREIGN KEY (turn_id) REFERENCES turns(id) ON DELETE CASCADE
);
""",
    "checkpoints": """
CREATE TABLE IF NOT EXISTS checkpoints (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    git_commit_hash TEXT NOT NULL,
    git_branch TEXT,
    parent_checkpoint_id TEXT,
    files_snapshot TEXT,
    diff_summary TEXT,
    agent_state TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    metadata TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (parent_checkpoint_id) REFERENCES checkpoints(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_checkpoints_session ON checkpoints(session_id);
CREATE INDEX IF NOT EXISTS idx_checkpoints_commit ON checkpoints(git_commit_hash);
CREATE INDEX IF NOT EXISTS idx_checkpoints_created ON checkpoints(created_at DESC);
""",
    "events": """
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    start_timestamp TEXT,
    end_timestamp TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    metadata TEXT
);
""",
    "event_sessions": """
CREATE TABLE IF NOT EXISTS event_sessions (
    event_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    added_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (event_id, session_id),
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
""",
    "event_checkpoints": """
CREATE TABLE IF NOT EXISTS event_checkpoints (
    event_id TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    added_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (event_id, checkpoint_id),
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
    FOREIGN KEY (checkpoint_id) REFERENCES checkpoints(id) ON DELETE CASCADE
);
""",
    "attributions": """
CREATE TABLE IF NOT EXISTS attributions (
    id TEXT PRIMARY KEY,
    checkpoint_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    attribution_type TEXT NOT NULL,
    agent_id TEXT,
    session_id TEXT,
    turn_id TEXT,
    confidence REAL DEFAULT 1.0,
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (checkpoint_id) REFERENCES checkpoints(id) ON DELETE CASCADE,
    FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE SET NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE SET NULL,
    FOREIGN KEY (turn_id) REFERENCES turns(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_attributions_checkpoint ON attributions(checkpoint_id);
CREATE INDEX IF NOT EXISTS idx_attributions_file ON attributions(file_path);
CREATE INDEX IF NOT EXISTS idx_attributions_agent ON attributions(agent_id);
""",
    "embeddings": """
CREATE TABLE IF NOT EXISTS embeddings (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    model_name TEXT NOT NULL,
    vector BLOB NOT NULL,
    dimensions INTEGER NOT NULL,
    text_hash TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_embeddings_source ON embeddings(source_type, source_id);
CREATE INDEX IF NOT EXISTS idx_embeddings_model ON embeddings(model_name);
""",
    "assessments": """
CREATE TABLE IF NOT EXISTS assessments (
    id TEXT PRIMARY KEY,
    checkpoint_id TEXT,
    verdict TEXT NOT NULL,
    impact_summary TEXT,
    roadmap_alignment TEXT,
    tidy_suggestion TEXT,
    diff_summary TEXT,
    feedback TEXT,
    feedback_reason TEXT,
    model_name TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (checkpoint_id) REFERENCES checkpoints(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_assessments_verdict ON assessments(verdict);
CREATE INDEX IF NOT EXISTS idx_assessments_created ON assessments(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_assessments_checkpoint ON assessments(checkpoint_id);
CREATE INDEX IF NOT EXISTS idx_assessments_feedback_recency
    ON assessments(verdict, created_at DESC, id DESC)
    WHERE feedback IS NOT NULL;
""",
    "decisions": """
CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    rationale TEXT,
    scope TEXT,
    staleness_status TEXT NOT NULL DEFAULT 'fresh',
    superseded_by_id TEXT,
    rejected_alternatives TEXT,
    supporting_evidence TEXT,
    auto_promotion_reset_at TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (superseded_by_id) REFERENCES decisions(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_decisions_staleness ON decisions(staleness_status);
CREATE INDEX IF NOT EXISTS idx_decisions_updated_at ON decisions(updated_at DESC);
""",
    "decision_commits": """
CREATE TABLE IF NOT EXISTS decision_commits (
    decision_id TEXT NOT NULL,
    commit_sha TEXT NOT NULL,
    added_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (decision_id, commit_sha),
    FOREIGN KEY (decision_id) REFERENCES decisions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_decision_commits_decision_id ON decision_commits(decision_id);
CREATE INDEX IF NOT EXISTS idx_decision_commits_commit_sha ON decision_commits(commit_sha);
""",
    "decision_checkpoints": """
CREATE TABLE IF NOT EXISTS decision_checkpoints (
    decision_id TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    added_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (decision_id, checkpoint_id),
    FOREIGN KEY (decision_id) REFERENCES decisions(id) ON DELETE CASCADE,
    FOREIGN KEY (checkpoint_id) REFERENCES checkpoints(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_decision_checkpoints_decision_id ON decision_checkpoints(decision_id);
CREATE INDEX IF NOT EXISTS idx_decision_checkpoints_checkpoint_id ON decision_checkpoints(checkpoint_id);
""",
    "decision_files": """
CREATE TABLE IF NOT EXISTS decision_files (
    decision_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    added_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (decision_id, file_path),
    FOREIGN KEY (decision_id) REFERENCES decisions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_decision_files_decision_id ON decision_files(decision_id);
CREATE INDEX IF NOT EXISTS idx_decision_files_file_path ON decision_files(file_path);
""",
    "decision_file_lineage": """
CREATE TABLE IF NOT EXISTS decision_file_lineage (
    old_path TEXT NOT NULL,
    new_path TEXT NOT NULL,
    commit_sha TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (old_path, new_path, commit_sha),
    CHECK (old_path <> new_path),
    CHECK (length(commit_sha) IN (40, 64))
);
CREATE INDEX IF NOT EXISTS idx_decision_file_lineage_old_path ON decision_file_lineage(old_path);
CREATE INDEX IF NOT EXISTS idx_decision_file_lineage_new_path ON decision_file_lineage(new_path);
""",
    "decision_file_lineage_suppressions": """
CREATE TABLE IF NOT EXISTS decision_file_lineage_suppressions (
    decision_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    suppressed_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (decision_id, file_path),
    FOREIGN KEY (decision_id) REFERENCES decisions(id) ON DELETE CASCADE
);
""",
    "decision_file_lineage_state": """
CREATE TABLE IF NOT EXISTS decision_file_lineage_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_scanned_commit TEXT,
    CHECK (last_scanned_commit IS NULL OR length(last_scanned_commit) IN (40, 64))
);
""",
    "decision_file_lineage_worktree_state": """
CREATE TABLE IF NOT EXISTS decision_file_lineage_worktree_state (
    worktree_git_dir TEXT PRIMARY KEY,
    last_scanned_commit TEXT,
    updated_at TEXT DEFAULT (datetime('now')),
    CHECK (last_scanned_commit IS NULL OR length(last_scanned_commit) IN (40, 64))
);
""",
    "decision_assessments": """
CREATE TABLE IF NOT EXISTS decision_assessments (
    decision_id TEXT NOT NULL,
    assessment_id TEXT NOT NULL,
    relation_type TEXT NOT NULL DEFAULT 'supports',
    added_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (decision_id, assessment_id, relation_type),
    FOREIGN KEY (decision_id) REFERENCES decisions(id) ON DELETE CASCADE,
    FOREIGN KEY (assessment_id) REFERENCES assessments(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_decision_assessments_decision_id ON decision_assessments(decision_id);
CREATE INDEX IF NOT EXISTS idx_decision_assessments_assessment_id ON decision_assessments(assessment_id);
""",
    "decision_outcomes": """
CREATE TABLE IF NOT EXISTS decision_outcomes (
    id TEXT PRIMARY KEY,
    decision_id TEXT NOT NULL,
    retrieval_selection_id TEXT,
    session_id TEXT,
    turn_id TEXT,
    outcome_type TEXT NOT NULL CHECK(outcome_type IN ('accepted', 'ignored', 'contradicted', 'refined', 'replaced')),
    note TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    provenance TEXT NOT NULL DEFAULT 'manual' CHECK(provenance IN ('manual', 'session_end', 'backfill', 'system')),
    FOREIGN KEY (decision_id) REFERENCES decisions(id) ON DELETE CASCADE,
    FOREIGN KEY (retrieval_selection_id) REFERENCES retrieval_selections(id) ON DELETE SET NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE SET NULL,
    FOREIGN KEY (turn_id) REFERENCES turns(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_decision_outcomes_decision_id ON decision_outcomes(decision_id);
CREATE INDEX IF NOT EXISTS idx_decision_outcomes_selection_id ON decision_outcomes(retrieval_selection_id);
CREATE INDEX IF NOT EXISTS idx_decision_outcomes_outcome_type ON decision_outcomes(outcome_type);
CREATE INDEX IF NOT EXISTS idx_decision_outcomes_created_at ON decision_outcomes(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_decision_outcomes_provenance ON decision_outcomes(provenance);
""",
    "assessment_relationships": """
CREATE TABLE IF NOT EXISTS assessment_relationships (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    relationship_type TEXT NOT NULL,
    note TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    CHECK (source_id != target_id),
    UNIQUE(source_id, target_id, relationship_type),
    FOREIGN KEY (source_id) REFERENCES assessments(id) ON DELETE CASCADE,
    FOREIGN KEY (target_id) REFERENCES assessments(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_assessment_rel_source ON assessment_relationships(source_id);
CREATE INDEX IF NOT EXISTS idx_assessment_rel_target ON assessment_relationships(target_id);
""",
    "sync_metadata": """
CREATE TABLE IF NOT EXISTS sync_metadata (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_export_at TEXT,
    last_import_at TEXT,
    sync_status TEXT DEFAULT 'idle',
    last_sync_error TEXT,
    last_sync_duration_ms INTEGER,
    sync_pid INTEGER
);
""",
    "ast_symbols": """
CREATE TABLE IF NOT EXISTS ast_symbols (
    id TEXT PRIMARY KEY,
    file_path TEXT NOT NULL,
    symbol_type TEXT NOT NULL,
    name TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    docstring TEXT,
    decorators TEXT,
    parent_name TEXT,
    turn_id TEXT,
    git_commit_hash TEXT,
    indexed_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (turn_id) REFERENCES turns(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_ast_file ON ast_symbols(file_path);
CREATE INDEX IF NOT EXISTS idx_ast_name ON ast_symbols(name);
CREATE INDEX IF NOT EXISTS idx_ast_type ON ast_symbols(symbol_type);
CREATE INDEX IF NOT EXISTS idx_ast_turn ON ast_symbols(turn_id);
""",
    "retrieval_events": """
CREATE TABLE IF NOT EXISTS retrieval_events (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    turn_id TEXT,
    source TEXT NOT NULL,
    search_type TEXT NOT NULL,
    target TEXT NOT NULL,
    query TEXT NOT NULL,
    file_filter TEXT,
    commit_filter TEXT,
    agent_filter TEXT,
    since_filter TEXT,
    result_count INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE SET NULL,
    FOREIGN KEY (turn_id) REFERENCES turns(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_retrieval_events_session ON retrieval_events(session_id);
CREATE INDEX IF NOT EXISTS idx_retrieval_events_created ON retrieval_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_retrieval_events_search_type ON retrieval_events(search_type);
""",
    "retrieval_selections": """
CREATE TABLE IF NOT EXISTS retrieval_selections (
    id TEXT PRIMARY KEY,
    retrieval_event_id TEXT NOT NULL,
    session_id TEXT,
    turn_id TEXT,
    result_type TEXT NOT NULL,
    result_id TEXT NOT NULL,
    rank INTEGER NOT NULL DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (retrieval_event_id) REFERENCES retrieval_events(id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE SET NULL,
    FOREIGN KEY (turn_id) REFERENCES turns(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_retrieval_selections_event ON retrieval_selections(retrieval_event_id);
CREATE INDEX IF NOT EXISTS idx_retrieval_selections_session ON retrieval_selections(session_id);
CREATE INDEX IF NOT EXISTS idx_retrieval_selections_result_type ON retrieval_selections(result_type);
""",
    "context_applications": """
CREATE TABLE IF NOT EXISTS context_applications (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    turn_id TEXT,
    retrieval_selection_id TEXT,
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    application_type TEXT NOT NULL,
    note TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    provenance TEXT NOT NULL DEFAULT 'manual' CHECK(provenance IN ('manual', 'session_end', 'backfill', 'system')),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE SET NULL,
    FOREIGN KEY (turn_id) REFERENCES turns(id) ON DELETE SET NULL,
    FOREIGN KEY (retrieval_selection_id) REFERENCES retrieval_selections(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_context_applications_session ON context_applications(session_id);
CREATE INDEX IF NOT EXISTS idx_context_applications_selection ON context_applications(retrieval_selection_id);
CREATE INDEX IF NOT EXISTS idx_context_applications_type ON context_applications(application_type);
CREATE INDEX IF NOT EXISTS idx_context_applications_created ON context_applications(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_context_applications_provenance ON context_applications(provenance);
""",
    "operation_events": """
CREATE TABLE IF NOT EXISTS operation_events (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    turn_id TEXT,
    source TEXT NOT NULL,
    operation_name TEXT NOT NULL,
    phase TEXT NOT NULL,
    status TEXT NOT NULL,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    error_class TEXT,
    message TEXT,
    metadata TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE SET NULL,
    FOREIGN KEY (turn_id) REFERENCES turns(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_operation_events_session ON operation_events(session_id);
CREATE INDEX IF NOT EXISTS idx_operation_events_created ON operation_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_operation_events_status ON operation_events(status);
""",
    "decision_candidates": """
CREATE TABLE IF NOT EXISTS decision_candidates (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    rationale TEXT,
    scope TEXT,
    rejected_alternatives TEXT,
    supporting_evidence TEXT,
    source_type TEXT NOT NULL CHECK(source_type IN ('session','checkpoint','assessment','archaeology')),
    source_id TEXT NOT NULL,
    session_id TEXT,
    checkpoint_id TEXT,
    assessment_id TEXT,
    files TEXT,
    confidence REAL NOT NULL DEFAULT 0.0,
    confidence_breakdown TEXT,
    review_status TEXT NOT NULL DEFAULT 'pending'
        CHECK(review_status IN ('pending','confirmed','rejected')),
    reviewed_at TEXT,
    reviewed_by TEXT,
    review_note TEXT,
    promoted_decision_id TEXT,
    dedup_key TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE SET NULL,
    FOREIGN KEY (checkpoint_id) REFERENCES checkpoints(id) ON DELETE SET NULL,
    FOREIGN KEY (assessment_id) REFERENCES assessments(id) ON DELETE SET NULL,
    FOREIGN KEY (promoted_decision_id) REFERENCES decisions(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_decision_candidates_review ON decision_candidates(review_status);
CREATE INDEX IF NOT EXISTS idx_decision_candidates_source ON decision_candidates(source_type, source_id);
CREATE INDEX IF NOT EXISTS idx_decision_candidates_confidence ON decision_candidates(confidence DESC);
CREATE INDEX IF NOT EXISTS idx_decision_candidates_dedup ON decision_candidates(dedup_key);
CREATE INDEX IF NOT EXISTS idx_decision_candidates_session ON decision_candidates(session_id);
CREATE UNIQUE INDEX IF NOT EXISTS uniq_decision_candidates_source_dedup
    ON decision_candidates(source_type, source_id, dedup_key);
""",
    "ranking_snapshots": """
CREATE TABLE IF NOT EXISTS ranking_snapshots (
    id TEXT PRIMARY KEY,
    retrieval_event_id TEXT,
    input_files TEXT,
    input_diff_text TEXT,
    input_commits TEXT,
    input_assessment_ids TEXT,
    scored_candidates TEXT NOT NULL,
    effective_limit INTEGER NOT NULL,
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (retrieval_event_id) REFERENCES retrieval_events(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_ranking_snapshots_event_id ON ranking_snapshots(retrieval_event_id);
CREATE INDEX IF NOT EXISTS idx_ranking_snapshots_created_at ON ranking_snapshots(created_at DESC);
""",
    "archaeology_processed": """
CREATE TABLE IF NOT EXISTS archaeology_processed (
    commit_sha TEXT PRIMARY KEY,
    candidate_count INTEGER NOT NULL DEFAULT 0,
    pr_body_processed INTEGER NOT NULL DEFAULT 0,
    processed_at TEXT DEFAULT (datetime('now'))
);
""",
    "verdict_samples": """
CREATE TABLE IF NOT EXISTS verdict_samples (
    sample_id TEXT PRIMARY KEY,
    sample_seed INTEGER NOT NULL,
    sample_size INTEGER NOT NULL CHECK(sample_size > 0),
    assessment_ids TEXT NOT NULL,
    created_at TEXT NOT NULL
);
""",
    "verdict_adjudications": """
CREATE TABLE IF NOT EXISTS verdict_adjudications (
    assessment_id TEXT PRIMARY KEY,
    sample_id TEXT NOT NULL,
    sample_seed INTEGER NOT NULL,
    source_verdict TEXT NOT NULL CHECK(source_verdict IN ('expand', 'narrow', 'neutral')),
    adjudicated_verdict TEXT NOT NULL CHECK(adjudicated_verdict IN ('expand', 'narrow', 'neutral')),
    adjudicator_kind TEXT NOT NULL CHECK(adjudicator_kind IN ('human', 'model')),
    adjudicator_id TEXT NOT NULL CHECK(TRIM(adjudicator_id) != ''),
    rubric_version TEXT NOT NULL CHECK(TRIM(rubric_version) != ''),
    created_at TEXT NOT NULL,
    FOREIGN KEY (assessment_id) REFERENCES assessments(id) ON DELETE CASCADE,
    FOREIGN KEY (sample_id) REFERENCES verdict_samples(sample_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_verdict_adjudications_sample ON verdict_adjudications(sample_id);
""",
}

# FTS5 virtual tables
FTS_TABLES = {
    "fts_turns": """
CREATE VIRTUAL TABLE IF NOT EXISTS fts_turns USING fts5(
    user_message,
    assistant_summary,
    content='turns',
    content_rowid='rowid'
);
""",
    "fts_events": """
CREATE VIRTUAL TABLE IF NOT EXISTS fts_events USING fts5(
    title,
    description,
    content='events',
    content_rowid='rowid'
);
""",
    "fts_sessions": """
CREATE VIRTUAL TABLE IF NOT EXISTS fts_sessions USING fts5(
    session_title,
    session_summary,
    content='sessions',
    content_rowid='rowid'
);
""",
    "fts_ast_symbols": """
CREATE VIRTUAL TABLE IF NOT EXISTS fts_ast_symbols USING fts5(
    name,
    qualified_name,
    docstring,
    file_path,
    content='ast_symbols',
    content_rowid='rowid'
);
""",
    "fts_decisions": """
CREATE VIRTUAL TABLE IF NOT EXISTS fts_decisions USING fts5(
    title,
    rationale,
    content='decisions',
    content_rowid='rowid'
);
""",
    "fts_decision_candidates": """
CREATE VIRTUAL TABLE IF NOT EXISTS fts_decision_candidates USING fts5(
    title,
    rationale,
    content='decision_candidates',
    content_rowid='rowid'
);
""",
}

# FTS5 sync triggers (9 total: 3 per FTS table)
FTS_TRIGGERS = {
    "fts_turns_ai": """
CREATE TRIGGER IF NOT EXISTS fts_turns_ai AFTER INSERT ON turns BEGIN
  INSERT INTO fts_turns(rowid, user_message, assistant_summary)
  VALUES (new.rowid, new.user_message, new.assistant_summary);
END;
""",
    "fts_turns_ad": """
CREATE TRIGGER IF NOT EXISTS fts_turns_ad AFTER DELETE ON turns BEGIN
  INSERT INTO fts_turns(fts_turns, rowid, user_message, assistant_summary)
  VALUES ('delete', old.rowid, old.user_message, old.assistant_summary);
END;
""",
    "fts_turns_au": """
CREATE TRIGGER IF NOT EXISTS fts_turns_au AFTER UPDATE ON turns BEGIN
  INSERT INTO fts_turns(fts_turns, rowid, user_message, assistant_summary)
  VALUES ('delete', old.rowid, old.user_message, old.assistant_summary);
  INSERT INTO fts_turns(rowid, user_message, assistant_summary)
  VALUES (new.rowid, new.user_message, new.assistant_summary);
END;
""",
    "fts_events_ai": """
CREATE TRIGGER IF NOT EXISTS fts_events_ai AFTER INSERT ON events BEGIN
  INSERT INTO fts_events(rowid, title, description)
  VALUES (new.rowid, new.title, new.description);
END;
""",
    "fts_events_ad": """
CREATE TRIGGER IF NOT EXISTS fts_events_ad AFTER DELETE ON events BEGIN
  INSERT INTO fts_events(fts_events, rowid, title, description)
  VALUES ('delete', old.rowid, old.title, old.description);
END;
""",
    "fts_events_au": """
CREATE TRIGGER IF NOT EXISTS fts_events_au AFTER UPDATE ON events BEGIN
  INSERT INTO fts_events(fts_events, rowid, title, description)
  VALUES ('delete', old.rowid, old.title, old.description);
  INSERT INTO fts_events(rowid, title, description)
  VALUES (new.rowid, new.title, new.description);
END;
""",
    "fts_sessions_ai": """
CREATE TRIGGER IF NOT EXISTS fts_sessions_ai AFTER INSERT ON sessions BEGIN
  INSERT INTO fts_sessions(rowid, session_title, session_summary)
  VALUES (new.rowid, new.session_title, new.session_summary);
END;
""",
    "fts_sessions_ad": """
CREATE TRIGGER IF NOT EXISTS fts_sessions_ad AFTER DELETE ON sessions BEGIN
  INSERT INTO fts_sessions(fts_sessions, rowid, session_title, session_summary)
  VALUES ('delete', old.rowid, old.session_title, old.session_summary);
END;
""",
    "fts_sessions_au": """
CREATE TRIGGER IF NOT EXISTS fts_sessions_au AFTER UPDATE ON sessions BEGIN
  INSERT INTO fts_sessions(fts_sessions, rowid, session_title, session_summary)
  VALUES ('delete', old.rowid, old.session_title, old.session_summary);
  INSERT INTO fts_sessions(rowid, session_title, session_summary)
  VALUES (new.rowid, new.session_title, new.session_summary);
END;
""",
    "fts_ast_symbols_ai": """
CREATE TRIGGER IF NOT EXISTS fts_ast_symbols_ai AFTER INSERT ON ast_symbols BEGIN
  INSERT INTO fts_ast_symbols(rowid, name, qualified_name, docstring, file_path)
  VALUES (new.rowid, new.name, new.qualified_name, new.docstring, new.file_path);
END;
""",
    "fts_ast_symbols_ad": """
CREATE TRIGGER IF NOT EXISTS fts_ast_symbols_ad AFTER DELETE ON ast_symbols BEGIN
  INSERT INTO fts_ast_symbols(fts_ast_symbols, rowid, name, qualified_name, docstring, file_path)
  VALUES ('delete', old.rowid, old.name, old.qualified_name, old.docstring, old.file_path);
END;
""",
    "fts_ast_symbols_au": """
CREATE TRIGGER IF NOT EXISTS fts_ast_symbols_au AFTER UPDATE ON ast_symbols BEGIN
  INSERT INTO fts_ast_symbols(fts_ast_symbols, rowid, name, qualified_name, docstring, file_path)
  VALUES ('delete', old.rowid, old.name, old.qualified_name, old.docstring, old.file_path);
  INSERT INTO fts_ast_symbols(rowid, name, qualified_name, docstring, file_path)
  VALUES (new.rowid, new.name, new.qualified_name, new.docstring, new.file_path);
END;
""",
    "fts_decisions_ai": """
CREATE TRIGGER IF NOT EXISTS fts_decisions_ai AFTER INSERT ON decisions BEGIN
  INSERT INTO fts_decisions(rowid, title, rationale)
  VALUES (new.rowid, new.title, new.rationale);
END;
""",
    "fts_decisions_ad": """
CREATE TRIGGER IF NOT EXISTS fts_decisions_ad AFTER DELETE ON decisions BEGIN
  INSERT INTO fts_decisions(fts_decisions, rowid, title, rationale)
  VALUES ('delete', old.rowid, old.title, old.rationale);
END;
""",
    "fts_decisions_au": """
CREATE TRIGGER IF NOT EXISTS fts_decisions_au AFTER UPDATE ON decisions BEGIN
  INSERT INTO fts_decisions(fts_decisions, rowid, title, rationale)
  VALUES ('delete', old.rowid, old.title, old.rationale);
  INSERT INTO fts_decisions(rowid, title, rationale)
  VALUES (new.rowid, new.title, new.rationale);
END;
""",
    "fts_decision_candidates_ai": """
CREATE TRIGGER IF NOT EXISTS fts_decision_candidates_ai AFTER INSERT ON decision_candidates BEGIN
  INSERT INTO fts_decision_candidates(rowid, title, rationale)
  VALUES (new.rowid, new.title, new.rationale);
END;
""",
    "fts_decision_candidates_ad": """
CREATE TRIGGER IF NOT EXISTS fts_decision_candidates_ad AFTER DELETE ON decision_candidates BEGIN
  INSERT INTO fts_decision_candidates(fts_decision_candidates, rowid, title, rationale)
  VALUES ('delete', old.rowid, old.title, old.rationale);
END;
""",
    "fts_decision_candidates_au": """
CREATE TRIGGER IF NOT EXISTS fts_decision_candidates_au AFTER UPDATE ON decision_candidates BEGIN
  INSERT INTO fts_decision_candidates(fts_decision_candidates, rowid, title, rationale)
  VALUES ('delete', old.rowid, old.title, old.rationale);
  INSERT INTO fts_decision_candidates(rowid, title, rationale)
  VALUES (new.rowid, new.title, new.rationale);
END;
""",
}


def get_all_schema_sql() -> list[str]:
    """Return all SQL statements needed to create the full schema."""
    statements = []
    for sql in TABLES.values():
        statements.extend(s.strip() for s in sql.strip().split(";") if s.strip())
    for sql in FTS_TABLES.values():
        statements.append(sql.strip().rstrip(";"))
    for sql in FTS_TRIGGERS.values():
        # Triggers contain semicolons inside, handle carefully
        statements.append(sql.strip())
    return statements
