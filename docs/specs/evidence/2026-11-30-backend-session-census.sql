-- Read-only census of EC's own LLM backend calls captured as sessions.
-- Run: sqlite3 -readonly .entirecontext/db/local.db < docs/specs/evidence/2026-11-30-backend-session-census.sql
-- Output is counts only (label|value...). It prints no prompt text, IDs, or paths.

-- Marking predicate proposed by the spec: first turn starts with one of the six
-- backend system-prompt prefixes, contains the CLIBackend separator, and the
-- session has no second turn.
CREATE TEMP TABLE marked AS
SELECT s.id FROM sessions s JOIN turns t ON t.session_id = s.id AND t.turn_number = 1
WHERE NOT EXISTS (SELECT 1 FROM turns t2 WHERE t2.session_id = s.id AND t2.turn_number > 1)
  AND instr(t.user_message, char(10) || char(10) || '---' || char(10) || char(10)) > 0
  -- Case-sensitive prefix test, as in migration v22; SQLite LIKE ignores ASCII case.
  AND (instr(t.user_message, 'You are a futures analyst grounded in Kent Beck') = 1
    OR instr(t.user_message, 'You are reviewing a coding session for architectural') = 1
    OR instr(t.user_message, 'You are reviewing a checkpoint''s code change summary') = 1
    OR instr(t.user_message, 'You are reviewing an assessment of a code change') = 1
    OR instr(t.user_message, 'You are reviewing a git commit patch for architectural') = 1
    OR instr(t.user_message, 'Summarize the user''s intent and goals from this coding session') = 1);

-- Broad prefixes, no separator and no turn-count condition: the recall ceiling.
CREATE TEMP TABLE broad AS
SELECT s.id, s.total_turns,
       instr(t.user_message, char(10) || char(10) || '---' || char(10) || char(10)) > 0 AS has_sep
FROM sessions s JOIN turns t ON t.session_id = s.id AND t.turn_number = 1
WHERE t.user_message LIKE 'You are a futures analyst%'
   OR t.user_message LIKE 'You are reviewing a %'
   OR t.user_message LIKE 'You are reviewing an %'
   OR t.user_message LIKE 'Summarize the user''s intent%';

SELECT 'sessions_total', COUNT(*) FROM sessions;
SELECT 'marked', COUNT(*) FROM marked;
SELECT 'marked_by_type', s.session_type, COUNT(*) FROM sessions s WHERE s.id IN (SELECT id FROM marked) GROUP BY 2 ORDER BY 2;
SELECT 'broad_prefix_match', COUNT(*), SUM(has_sep), SUM(NOT has_sep), SUM(has_sep AND total_turns > 1) FROM broad;
SELECT 'broad_with_sep_not_marked', COUNT(*) FROM broad WHERE has_sep AND id NOT IN (SELECT id FROM marked);
SELECT 'marked_still_active', COUNT(*) FROM sessions WHERE ended_at IS NULL AND id IN (SELECT id FROM marked);

-- applied_context_rate = sessions_with_application / sessions_with_selection (core/dashboard.py).
SELECT 'denominator_now', COUNT(DISTINCT rs.session_id) FROM retrieval_selections rs
  JOIN sessions s ON s.id = rs.session_id WHERE s.ended_at IS NOT NULL;
SELECT 'denominator_after', COUNT(DISTINCT rs.session_id) FROM retrieval_selections rs
  JOIN sessions s ON s.id = rs.session_id WHERE s.ended_at IS NOT NULL AND s.id NOT IN (SELECT id FROM marked);
SELECT 'numerator_in_marked', COUNT(DISTINCT rs.session_id) FROM context_applications ca
  JOIN retrieval_selections rs ON rs.id = ca.retrieval_selection_id
  JOIN sessions s ON s.id = rs.session_id WHERE s.ended_at IS NOT NULL AND s.id IN (SELECT id FROM marked);
SELECT 'numerator_now', COUNT(DISTINCT rs.session_id) FROM context_applications ca
  JOIN retrieval_selections rs ON rs.id = ca.retrieval_selection_id
  JOIN sessions s ON s.id = rs.session_id WHERE s.ended_at IS NOT NULL;

-- Rows that reference marked sessions.
SELECT 'retrieval_events', COUNT(*), SUM(session_id IN (SELECT id FROM marked)) FROM retrieval_events;
SELECT 'retrieval_events_with_selection', COUNT(DISTINCT re.id),
       COUNT(DISTINCT CASE WHEN re.session_id IS NULL OR re.session_id NOT IN (SELECT id FROM marked) THEN re.id END)
  FROM retrieval_events re JOIN retrieval_selections rs ON rs.retrieval_event_id = re.id;
SELECT 'checkpoints', COUNT(*), SUM(session_id IN (SELECT id FROM marked)),
       SUM(session_id IN (SELECT id FROM marked) AND (diff_summary IS NULL OR diff_summary = '')) FROM checkpoints;
SELECT 'assessments', COUNT(*), SUM(checkpoint_id IN (SELECT c.id FROM checkpoints c WHERE c.session_id IN (SELECT id FROM marked))) FROM assessments;
SELECT 'context_applications', COUNT(*), SUM(session_id IN (SELECT id FROM marked)) FROM context_applications;

-- Distill and lesson-reuse inputs: which rows an exclusion would hide.
SELECT 'assessments_feedback_split',
  (SELECT COUNT(*) FROM assessments),
  (SELECT COUNT(*) FROM assessments WHERE feedback IS NOT NULL),
  (SELECT COUNT(*) FROM assessments a JOIN checkpoints c ON c.id = a.checkpoint_id
     WHERE c.session_id IN (SELECT id FROM marked) AND a.feedback IS NOT NULL),
  (SELECT COUNT(*) FROM assessments a WHERE a.checkpoint_id IS NULL OR a.checkpoint_id NOT IN
     (SELECT c.id FROM checkpoints c WHERE c.session_id IN (SELECT id FROM marked))),
  (SELECT COUNT(*) FROM assessments a WHERE a.feedback IS NOT NULL AND (a.checkpoint_id IS NULL OR a.checkpoint_id NOT IN
     (SELECT c.id FROM checkpoints c WHERE c.session_id IN (SELECT id FROM marked))));
SELECT 'context_applications_after', COUNT(*), SUM(source_type IN ('assessment', 'lesson'))
  FROM context_applications WHERE session_id IS NULL OR session_id NOT IN (SELECT id FROM marked);

-- Capture-score inputs with marked sessions excluded (mirrors core/dashboard.py).
SELECT 'capture_inputs_after',
  (SELECT COUNT(*) FROM sessions WHERE id NOT IN (SELECT id FROM marked)),
  (SELECT COUNT(*) FROM turns WHERE session_id NOT IN (SELECT id FROM marked)),
  (SELECT COUNT(*) FROM turns WHERE session_id NOT IN (SELECT id FROM marked)
     AND files_touched IS NOT NULL AND TRIM(files_touched) NOT IN ('', '[]')),
  (SELECT COUNT(*) FROM sessions s WHERE s.ended_at IS NOT NULL AND s.id NOT IN (SELECT id FROM marked) AND (
     EXISTS (SELECT 1 FROM turns t WHERE t.session_id = s.id AND (
       (t.files_touched IS NOT NULL AND TRIM(t.files_touched) NOT IN ('', '[]'))
       OR (t.git_commit_hash IS NOT NULL AND TRIM(t.git_commit_hash) != '')))
     OR EXISTS (SELECT 1 FROM checkpoints c WHERE c.session_id = s.id))),
  (SELECT COUNT(DISTINCT s.id) FROM sessions s JOIN checkpoints c ON c.session_id = s.id
     WHERE s.ended_at IS NOT NULL AND s.id NOT IN (SELECT id FROM marked));
SELECT 'ended_sessions_after', COUNT(*) FROM sessions WHERE ended_at IS NOT NULL AND id NOT IN (SELECT id FROM marked);
SELECT 'retrieval_sessions_after', COUNT(DISTINCT re.session_id) FROM retrieval_events re
  JOIN sessions s ON s.id = re.session_id WHERE s.id NOT IN (SELECT id FROM marked);
