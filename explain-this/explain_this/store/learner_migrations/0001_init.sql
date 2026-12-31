-- Machine-wide learner data across every project.
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE events(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, session_id TEXT NOT NULL,
  project_id TEXT, lesson_slug TEXT, step_id TEXT, question_id TEXT,
  kind TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '{}');
CREATE INDEX events_lesson ON events(project_id, lesson_slug);

CREATE TABLE review_items(
  id INTEGER PRIMARY KEY,
  project_id TEXT NOT NULL, lesson_slug TEXT NOT NULL, question_id TEXT NOT NULL,
  concept_ids TEXT NOT NULL DEFAULT '[]',
  question TEXT NOT NULL,          -- full Question JSON
  cited_snapshot TEXT NOT NULL,    -- JSON list of {unit_id, path, start_line, end_line, text}
  source_rev TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','retired','stale')),
  created_at TEXT NOT NULL,
  UNIQUE (project_id, lesson_slug, question_id));

CREATE TABLE fsrs_state(item_id INTEGER PRIMARY KEY REFERENCES review_items(id) ON DELETE CASCADE,
  card TEXT NOT NULL, due TEXT NOT NULL);

CREATE TABLE answers(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, session_id TEXT NOT NULL,
  project_id TEXT, lesson_slug TEXT, question_id TEXT NOT NULL, review_item_id INTEGER,
  phase TEXT NOT NULL CHECK (phase IN ('pre','lesson','review')),
  format TEXT NOT NULL, response TEXT NOT NULL, correct REAL,
  graded_by TEXT NOT NULL CHECK (graded_by IN ('page','self')),
  confidence INT, latency_ms INT, fsrs_rating INT);

CREATE TABLE question_ratings(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, answer_id INTEGER REFERENCES answers(id),
  project_id TEXT, lesson_slug TEXT, question_id TEXT NOT NULL,
  rating INT NOT NULL CHECK (rating IN (-1, 1)), reasons TEXT NOT NULL DEFAULT '[]',
  answered_correctly REAL);

CREATE TABLE question_exemplars(
  id INTEGER PRIMARY KEY, project_id TEXT, question TEXT NOT NULL,
  question_type TEXT NOT NULL, format TEXT NOT NULL, score REAL NOT NULL, added_at TEXT NOT NULL);
