-- Which build (lesson.js meta.build_id; meta.built_at before 0004) produced each event.
ALTER TABLE events ADD COLUMN build TEXT;
