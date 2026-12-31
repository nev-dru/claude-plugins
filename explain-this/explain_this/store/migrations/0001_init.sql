-- One project's knowledge store: its files, the units in them and the edges between those.
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE sources(
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('repo_file','doc','manual','notes')),
  uri TEXT UNIQUE NOT NULL, content_hash TEXT NOT NULL, parser TEXT, indexed_at TEXT);

CREATE TABLE nodes(
  id INTEGER PRIMARY KEY,
  source_id INTEGER REFERENCES sources(id) ON DELETE CASCADE,
  layer TEXT NOT NULL CHECK (layer IN ('structure','entity','concept')),
  kind TEXT NOT NULL,
  key TEXT UNIQUE NOT NULL,
  name TEXT, title TEXT, signature TEXT, body TEXT, summary TEXT,
  path TEXT, start_line INT, end_line INT, page INT, char_start INT, char_end INT,
  token_count INT, content_hash TEXT,
  attrs TEXT,
  method TEXT NOT NULL);
CREATE INDEX nodes_path ON nodes(path);
CREATE INDEX nodes_name ON nodes(name);

CREATE TABLE edge_kinds(
  kind TEXT PRIMARY KEY, layer TEXT, ppr_weight REAL, reverse_weight REAL,
  retrieve INT, order_by INT, review INT, description TEXT);

INSERT INTO edge_kinds(kind, layer, ppr_weight, reverse_weight, retrieve, order_by, review, description) VALUES
  ('contains',        'structure', 0.3, 0.3, 1, 0, 0, 'parent contains child'),
  ('next',            'structure', 0.2, 0.2, 1, 1, 0, 'sequence'),
  ('defines',         'structure', 1.0, 0.8, 1, 1, 0, 'definition → use'),
  ('refers_to',       'structure', 0.8, 0.4, 1, 0, 0, 'explicit cross-reference'),
  ('caption_of',      'structure', 0.5, 0.5, 1, 0, 0, 'caption → figure/table'),
  ('calls',           'structure', 0.8, 0.5, 1, 0, 0, 'code call'),
  ('references',      'structure', 0.6, 0.4, 1, 0, 0, 'code type/name reference'),
  ('inherits',        'structure', 0.7, 0.5, 1, 0, 0, 'class inheritance'),
  ('imports',         'structure', 0.3, 0.2, 1, 0, 0, 'module import'),
  ('tests',           'structure', 0.6, 0.6, 1, 0, 0, 'test → code under test'),
  ('links_to',        'structure', 0.5, 0.4, 1, 0, 0, 'wikilink'),
  ('embeds',          'structure', 0.5, 0.4, 1, 0, 0, 'embed'),
  ('warns_about',     'structure', 1.0, 1.0, 1, 0, 0, 'warning → step (mandatory slot)'),
  ('mentions',        'entity',    0.5, 0.5, 1, 0, 0, 'passage → entity (LLM, grounded)'),
  ('synonym',         'entity',    0.4, 0.4, 1, 0, 0, 'entity ↔ entity'),
  ('similar',         'structure', 0.2, 0.2, 1, 0, 0, 'lexical/vector similarity'),
  ('requires',        'entity',    0.7, 0.5, 1, 0, 0, 'requirement relation'),
  ('constrains',      'entity',    0.7, 0.5, 1, 0, 0, 'requirement relation'),
  ('depends_on',      'entity',    0.7, 0.5, 1, 0, 0, 'requirement relation'),
  ('refines',         'entity',    0.7, 0.5, 1, 0, 0, 'requirement relation'),
  ('conflicts_with',  'entity',    0.7, 0.5, 1, 0, 0, 'requirement conflict'),
  ('precondition_of', 'structure', 0.8, 0.6, 1, 1, 0, 'manual precondition'),
  ('step_of',         'structure', 0.8, 0.6, 1, 1, 0, 'manual step'),
  ('operates',        'entity',    0.8, 0.6, 1, 0, 0, 'step → control'),
  ('about',           'concept',   1.0, 0.6, 1, 0, 1, 'concept → grounding passage/code'),
  ('prereq_of',       'concept',   0.5, 0.3, 0, 1, 1, 'concept → dependent concept'),
  ('related',         'concept',   0.3, 0.3, 0, 0, 1, 'soft link (mutual prereq judgement)'),
  ('contradicts',     'concept',   0.5, 0.5, 1, 0, 0, 'sources disagree'),
  ('encompasses',     'concept',   0.0, 0.0, 0, 0, 1, 'review credit only');

CREATE TABLE edges(
  id INTEGER PRIMARY KEY,
  src INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
  dst INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
  kind TEXT NOT NULL REFERENCES edge_kinds(kind),
  weight REAL DEFAULT 1.0, confidence REAL DEFAULT 1.0,
  method TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'auto' CHECK (status IN ('auto','accepted','rejected','quarantined','stale')),
  UNIQUE (src, dst, kind));
CREATE INDEX edges_src ON edges(src, kind);
CREATE INDEX edges_dst ON edges(dst, kind);

CREATE TABLE evidence(
  id INTEGER PRIMARY KEY,
  node_id INTEGER REFERENCES nodes(id) ON DELETE CASCADE,
  edge_id INTEGER REFERENCES edges(id) ON DELETE CASCADE,
  passage_id INTEGER REFERENCES nodes(id) ON DELETE CASCADE,
  char_start INT, char_end INT, quote TEXT, match_score REAL);

CREATE TABLE aliases(node_id INTEGER REFERENCES nodes(id) ON DELETE CASCADE,
  alias TEXT, origin TEXT, PRIMARY KEY (node_id, alias));
CREATE TABLE unresolved_refs(src_node INTEGER REFERENCES nodes(id) ON DELETE CASCADE,
  name TEXT, ref_kind TEXT, line INT);
CREATE TABLE llm_cache(key TEXT PRIMARY KEY, response TEXT, created_at TEXT);

CREATE VIRTUAL TABLE nodes_fts USING fts5(
  name, title, signature, summary, body,
  content='nodes', content_rowid='id', tokenize="unicode61 tokenchars '_'");
CREATE VIRTUAL TABLE names_tri USING fts5(name, content='nodes', content_rowid='id', tokenize='trigram');

CREATE TRIGGER nodes_ai AFTER INSERT ON nodes BEGIN
  INSERT INTO nodes_fts(rowid, name, title, signature, summary, body)
    VALUES (new.id, new.name, new.title, new.signature, new.summary, new.body);
  INSERT INTO names_tri(rowid, name) VALUES (new.id, new.name);
END;
CREATE TRIGGER nodes_ad AFTER DELETE ON nodes BEGIN
  INSERT INTO nodes_fts(nodes_fts, rowid, name, title, signature, summary, body)
    VALUES ('delete', old.id, old.name, old.title, old.signature, old.summary, old.body);
  INSERT INTO names_tri(names_tri, rowid, name) VALUES ('delete', old.id, old.name);
END;
CREATE TRIGGER nodes_au AFTER UPDATE ON nodes BEGIN
  INSERT INTO nodes_fts(nodes_fts, rowid, name, title, signature, summary, body)
    VALUES ('delete', old.id, old.name, old.title, old.signature, old.summary, old.body);
  INSERT INTO names_tri(names_tri, rowid, name) VALUES ('delete', old.id, old.name);
  INSERT INTO nodes_fts(rowid, name, title, signature, summary, body)
    VALUES (new.id, new.name, new.title, new.signature, new.summary, new.body);
  INSERT INTO names_tri(rowid, name) VALUES (new.id, new.name);
END;

CREATE TABLE curricula(id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, title TEXT,
  created_at TEXT, outline TEXT);

CREATE TABLE lessons(
  id INTEGER PRIMARY KEY,
  slug TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL,
  curriculum_id INTEGER REFERENCES curricula(id),
  seed TEXT, created_at TEXT,
  tool_commit TEXT, tool_dirty INT NOT NULL DEFAULT 0,
  target_repo TEXT, target_commit TEXT,
  prompt_hashes TEXT, models TEXT, variant TEXT, depth TEXT, audio_on INT);
CREATE TABLE lesson_patches(lesson_id INTEGER PRIMARY KEY REFERENCES lessons(id) ON DELETE CASCADE,
  diff TEXT NOT NULL);
CREATE TABLE lesson_steps(id INTEGER PRIMARY KEY,
  lesson_id INT NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
  ord INT NOT NULL, step_key TEXT NOT NULL, goal TEXT,
  concept_id INT REFERENCES nodes(id), target_ids TEXT, status TEXT NOT NULL DEFAULT 'pending');
CREATE TABLE step_context(step_id INT NOT NULL REFERENCES lesson_steps(id) ON DELETE CASCADE,
  node_id INT NOT NULL, rank INT, tokens INT, depth INT, render TEXT, reason TEXT);
CREATE TABLE eval_runs(id INTEGER PRIMARY KEY, tool_commit TEXT, prompt_hashes TEXT, models TEXT,
  fixture TEXT, trial INT, metrics TEXT, ts TEXT);
