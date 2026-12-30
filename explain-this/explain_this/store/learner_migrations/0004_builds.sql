-- Every build of every lesson, so learning data maps to the tool commit that made it. Events, answers and
-- ratings carry the build_id from lesson.js meta.
CREATE TABLE builds(
  build_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, lesson_slug TEXT NOT NULL, built_at TEXT NOT NULL,
  tool_commit TEXT, tool_dirty INT NOT NULL DEFAULT 0, tool_patch TEXT, target_commit TEXT);
CREATE INDEX builds_lesson ON builds(project_id, lesson_slug);
ALTER TABLE answers ADD COLUMN build TEXT;
ALTER TABLE question_ratings ADD COLUMN build TEXT;
