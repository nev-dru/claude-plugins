import { expect, test } from 'claude-code/testing'
import { parseCards, distinctiveTerms, findReuse, isFailure, failureNote, isReadOnlyProbe, ctxCommand, firstULID, firstRef, normalizeQuery } from '../hooks/signals.js'

test('parseCards reads ctx search and get output', async () => {
  const out = '[01J9ZK3Q7R8M2V5X1B4N6D8F0A] Billing retries are not idempotent  (gotcha · payments-api · 2026-09-14)\nRetrying POST /charges…\n\n[01J9ZK3Q7R8M2V5X1B4N6D8F0C] Retries use exponential backoff  (convention · payments-api · 2026-09-20)\n'
  expect(parseCards(out)).toEqual([
    { id: '01J9ZK3Q7R8M2V5X1B4N6D8F0A', title: 'Billing retries are not idempotent' },
    { id: '01J9ZK3Q7R8M2V5X1B4N6D8F0C', title: 'Retries use exponential backoff' },
  ])
})

// Shared-hub plan, "Show who wrote each note": a pointer names the author, and the pane still shows the title alone.
test('parseCards reads a pointer that names its author', async () => {
  expect(parseCards('[orbit:notes/upload-retries.md] Upload retries stop after 7 attempts  (by Dana Reyes, edited by Sam Okafor) → ctx get orbit:notes/upload-retries.md')).toEqual([
    { id: 'orbit:notes/upload-retries.md', title: 'Upload retries stop after 7 attempts' },
  ])
})

// Ask: a pointer to a note past its age limit says so. The pane lists such a pointer by its title alone.
test('parseCards reads a pointer that says its note is old', async () => {
  expect(parseCards('[orbit:notes/upload-retries.md] Upload retries stop after 7 attempts  (⚠ 22mo old · by Dana Reyes) → ctx get orbit:notes/upload-retries.md')).toEqual([
    { id: 'orbit:notes/upload-retries.md', title: 'Upload retries stop after 7 attempts' },
  ])
})

test('distinctiveTerms keeps identifiers and drops common words', async () => {
  const terms = distinctiveTerms('Always pass Idempotency-Key. RUMBA_REPORT_MARKDOWN is read in docs/ci.md; the default version requires python:3.12 and build_prefix.')
  expect(terms).toContain('Idempotency-Key')
  expect(terms).toContain('RUMBA_REPORT_MARKDOWN')
  expect(terms).toContain('docs/ci.md')
  expect(terms).toContain('build_prefix')
  expect(terms).not.toContain('default')
  expect(terms).not.toContain('version')
  expect(terms).not.toContain('requires')
  // numbers and ordinary long words are not evidence that an entry was applied
  const weak = distinctiveTerms('Python >=3.12,<3.13 is the workspace standard; supported features are documented.')
  expect(weak).not.toContain('3.12')
  expect(weak).not.toContain('>=3.12')
  expect(weak).not.toContain('workspace')
  expect(weak).not.toContain('supported')
  expect(weak).not.toContain('documented')
})

test('findReuse matches a term on a word boundary only', async () => {
  const terms = ['Idempotency-Key', 'build_prefix']
  expect(findReuse(terms, 'headers["Idempotency-Key"] = key')).toBe('Idempotency-Key')
  expect(findReuse(terms, 'call rebuild_prefix_cache()')).toBeNull()
  expect(findReuse(terms, 'nothing here')).toBeNull()
})

test('isFailure recognises Bash tool failures', async () => {
  expect(isFailure('Exit code 1\nError: cannot find module')).toBe(true)
  expect(isFailure('zsh: command not found: ctxx')).toBe(true)
  expect(isFailure('ok\n')).toBe(false)
  expect(isFailure('the word error appears mid-sentence but nothing failed')).toBe(false)
})

test('normalizeQuery folds case, quotes and spacing', async () => {
  expect(normalizeQuery('  "Python  Version" ')).toBe('python version')
})

// ---- fix pass ----
test('parseCards stops a title at the pointer arrow', async () => {
  expect(parseCards('[01J9ZK3Q7R8M2V5X1B4N6D8F0A] Billing retries → ctx get 01J9ZK3Q7R8M2V5X1B4N6D8F0A\n')).toEqual([{ id: '01J9ZK3Q7R8M2V5X1B4N6D8F0A', title: 'Billing retries' }])
})

test('ubiquitous file names are not reuse evidence', async () => {
  const terms = distinctiveTerms('Edit CLAUDE.md and README.md, then pyproject.toml; the real signal is RUMBA_HITL.')
  expect(terms).not.toContain('CLAUDE.md')
  expect(terms).not.toContain('README.md')
  expect(terms).not.toContain('pyproject.toml')
  expect(terms).toContain('RUMBA_HITL')
})

test('isFailure for Bash means a non-zero exit, and failureNote picks the failing line', async () => {
  expect(isFailure('INFO started\nError: disk full\n')).toBe(false) // log output, not a failure
  expect(isFailure('Exit code 2\nmake: *** No rule')).toBe(true)
  expect(failureNote('INFO started\nExit code 1\ncurl: (22) error 400')).toBe('Exit code 1')
})

test('read-only probes are not suspect evidence', async () => {
  for (const c of ['grep -rn "Idempotency-Key" src/', 'rg Idempotency-Key', 'git grep -n Idempotency-Key', 'diff a b', 'test -f x', '[ -f x ]', 'ls src/pay', 'cat pyproject.toml', 'find . -name "*.py"', 'which ctx']) {
    expect(isReadOnlyProbe(c)).toBe(true)
  }
  for (const c of ['curl -H "Idempotency-Key: 1" https://x', 'make test', 'python -m pytest', 'npm run build']) {
    expect(isReadOnlyProbe(c)).toBe(false)
  }
})

test('ctxCommand parses the first ctx invocation only', async () => {
  expect(ctxCommand('ctx search "x" && ctx get ID')).toEqual({ sub: 'search', rest: '"x"' })
  expect(ctxCommand('ctx get --section Do 01J9ZK3Q7R8M2V5X1B4N6D8F0A | head')).toEqual({ sub: 'get', rest: '--section Do 01J9ZK3Q7R8M2V5X1B4N6D8F0A' })
  expect(ctxCommand('ctx feedback ID wrong --note x')).toEqual({ sub: 'feedback', rest: 'ID wrong --note x' })
  expect(ctxCommand('echo ctx search')).toBeNull()
  expect(firstULID('--section Do 01J9ZK3Q7R8M2V5X1B4N6D8F0A')).toBe('01J9ZK3Q7R8M2V5X1B4N6D8F0A')
})

test('parseCards and firstRef read hub keys', async () => {
  const out = '[team/01J9ZK3Q7R8M2V5X1B4N6D8F0A] Billing retries  (gotcha · payments-api · 2026-09-14 · 3w)\ns\n\n' +
    '[claude-memory:-Users-x-dev-rumbaw/memory/vex.md] vex static models  (reference · rumbaw memory · 2026-09-02 · 5w)\n'
  expect(parseCards(out)).toEqual([
    { id: 'team/01J9ZK3Q7R8M2V5X1B4N6D8F0A', title: 'Billing retries' },
    { id: 'claude-memory:-Users-x-dev-rumbaw/memory/vex.md', title: 'vex static models' },
  ])
  expect(firstRef('--section Do team/01J9ZK3Q7R8M2V5X1B4N6D8F0A')).toBe('team/01J9ZK3Q7R8M2V5X1B4N6D8F0A')
  expect(distinctiveTerms('see team/01J9ZK3Q7R8M2V5X1B4N6D8F0A and docs/ci.md')).toEqual(['docs/ci.md'])
})

test('vault keys with spaces are read from cards and from quoted ctx get arguments', async () => {
  const out = '[vault:Area 19/My Note 1759.md] My note  (note · vault · 2026-10-01 · 2w)\ns\n\n[team/01J9ZK3Q7R8M2V5X1B4N6D8F0A] Billing retries  (gotcha · payments-api · 2026-09-14 · 3w)\n'
  expect(parseCards(out)).toEqual([
    { id: 'vault:Area 19/My Note 1759.md', title: 'My note' },
    { id: 'team/01J9ZK3Q7R8M2V5X1B4N6D8F0A', title: 'Billing retries' },
  ])
  expect(firstRef('"vault:Area 19/My Note 1759.md" --section Do')).toBe('vault:Area 19/My Note 1759.md')
  expect(firstRef("--full 'vault:Area 19/My Note.md'")).toBe('vault:Area 19/My Note.md')
})
