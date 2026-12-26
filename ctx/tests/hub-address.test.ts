import { expect, mock, test } from 'claude-code/testing'

// The plugin's setting Shared hub address (userConfig hub_address) holds a shared hub's git address, and the
// mod registers that address as an editable hub at session start; an empty setting adds nothing. The
// process.run stub stands in for the ctx tool and answers with what the tool printed for the same command
// in a home with no credentials, so these check what the mod asks of the tool and what it shows the person.

const ADDRESS = 'git@gitlab.com:acme/shared-notes.git'
const ADDED = 'added hub shared-notes (editable, team): shared-notes 1 · claude-memory 0 · personal 0 (missing) · repo-docs 0\n'
const ALREADY = 'hub shared-notes already reads git@gitlab.com:acme/shared-notes.git (editable, team); nothing added\n'
const REFUSED =
  "ctx: could not clone git@gitlab.com:acme/shared-notes.git: git's own sign-in for gitlab.com is missing, or it cannot read this repository\n" +
  'ctx asks for no password of its own: git signs in with your SSH key or credential helper. See what git answers with: git ls-remote git@gitlab.com:acme/shared-notes.git\n'
const HOST_KEY =
  "ctx: could not clone git@gitlab.com:acme/shared-notes.git: ssh did not accept the host key of gitlab.com. If this is your first connection to it, answer ssh's question once yourself: git ls-remote git@gitlab.com:acme/shared-notes.git\n"
// Read from a local repository whose only branch is master, with this address in place of that one.
const NO_BRANCH =
  'ctx: could not clone git@gitlab.com:acme/shared-notes.git: it has no branch main\n' +
  'Name the branch it has: ctx hub add git@gitlab.com:acme/shared-notes.git --branch <name> --editable\n'

// `ctx status --json` as the tool printed it in a fresh home, which holds only the three built-in hubs, and
// in the same home after a shared repository was joined. The home's own path is cut from memory_path.
const STATUS_NO_TEAM_HUB = '{"build_id":"63badd37888f2be9","built_at":"2026-12-26T20:29:42Z","corpus_sha":"63badd37888f2be9","doc_count":0,"active":0,"scopes":{},"index_age_days":0,"review_due":0,"review_due_ids":[],"memory_path":"/home/dev/.claude/projects/-work/memory/MEMORY.md","memory_lines":0,"sources":[],"hubs":[{"name":"claude-memory","visibility":"private","mode":"read-only","format":"builtin:claude-memory","notes":0,"active":0,"scopes":{},"state":"ok","skipped":0,"entries_hash":"e3b0c44298fc1c14"},{"name":"personal","visibility":"private","mode":"editable","format":"builtin:ctx-personal","notes":0,"active":0,"scopes":{},"state":"ok","skipped":0,"entries_hash":"e3b0c44298fc1c14"},{"name":"repo-docs","visibility":"private","mode":"read-only","format":"builtin:repo-docs","notes":0,"active":0,"scopes":{},"state":"ok","skipped":0,"entries_hash":"e3b0c44298fc1c14"}],"entries_hash":"e3b0c44298fc1c14","l1_tokens":0,"l2_rules":0,"local_claude_tokens":0,"global_claude_tokens":0,"personal_entries":0,"personal_projects":0,"default_hub":"personal"}\n'
const STATUS_TEAM_HUB = '{"build_id":"75f8562764a100cc","built_at":"2026-12-26T20:29:56Z","corpus_sha":"75f8562764a100cc","doc_count":1,"active":1,"scopes":{"hub":1},"index_age_days":0,"review_due":0,"review_due_ids":[],"memory_path":"/home/dev/.claude/projects/-work/memory/MEMORY.md","memory_lines":0,"sources":[],"hubs":[{"name":"shared-notes","visibility":"team","mode":"editable","format":"builtin:ctx-agent","notes":1,"active":1,"scopes":{"hub":1},"state":"ok","last_sync":"2026-12-26T20:29:56Z","skipped":0,"entries_hash":"8fdc6c617d6a056a"},{"name":"claude-memory","visibility":"private","mode":"read-only","format":"builtin:claude-memory","notes":0,"active":0,"scopes":{},"state":"ok","skipped":0,"entries_hash":"e3b0c44298fc1c14"},{"name":"personal","visibility":"private","mode":"editable","format":"builtin:ctx-personal","notes":0,"active":0,"scopes":{},"state":"ok","skipped":0,"entries_hash":"e3b0c44298fc1c14"},{"name":"repo-docs","visibility":"private","mode":"read-only","format":"builtin:repo-docs","notes":0,"active":0,"scopes":{},"state":"ok","skipped":0,"entries_hash":"e3b0c44298fc1c14"}],"entries_hash":"6dda3475a5f1d1fa","l1_tokens":0,"l2_rules":0,"local_claude_tokens":0,"global_claude_tokens":0,"personal_entries":0,"personal_projects":0,"main_hub":"shared-notes","default_hub":"personal"}\n'
// `ctx sync --check` and `ctx status --json` as the tool printed them right after the first background sync
// started in a home that holds 36 small git repositories: that sync held the tool's lock for two seconds
// while it walked them, and there was no index yet. The home's own path is cut from the error.
const NO_INDEX_CHECK = 'index: missing or invalid (run ctx sync)\n'
const NO_INDEX_STATUS = '{"error":"no index found (looked for --index, ./.ctx/index.db, /home/dev/.config/ctx/index/index.db); run `ctx sync`"}\n'
const JOIN_HINT = /to join a shared hub: \/plugin configure ctx@nev-dru/

// What session.start carries under the REPL, and for a -p run, the SDK, the desktop app and VS Code.
const TERMINAL_START = { surface: 'terminal', isInteractive: true, cwd: '/work' } as const
const NO_SURFACE_START = { surface: null, isInteractive: false, cwd: '/work' } as const
const DESKTOP = { surface: 'desktop', clientId: 'desktop:default' } as const

const PANE = { plugin: 'ctx', component: 'Pane', requestId: 'ctx', surface: 'terminal', viewport: { columns: 120, rows: 40 },
  props: { title: 'ctx', isFocused: true, bodyColumns: 60, placement: 'inline', scroll: { offset: 0, bodyRows: 10 }, view: {} } } as const
const BAND = { plugin: 'ctx', component: 'AbovePrompt', requestId: 'One instance', surface: 'terminal', viewport: { columns: 120, rows: 40 },
  props: { hasSurvey: false, isWorking: false, maxRows: 3, bodyColumns: 100, scroll: { offset: 0, bodyRows: 3 }, view: {} } } as const

// stubs answers in Claude Code's place and in the tool's: `hub add` gets the given answer, `status` the
// given reading when there is one, every other call an index line. A test that follows the tool through a
// session passes { check, status } instead, and changes what `sync --check` and `status` print as it goes.
// `surfaces` is the roster $.session.surfaces() answers with, which a test adds to before a client
// attaches: a terminal session's by default, [] for a -p run, the SDK, or the desktop app before it
// attached. It returns the hub commands the mod ran, every tool command in the order it ran, and the
// commands it registered.
function stubs(on, hubAdd, status = 'index: b1\n', surfaces = ['terminal']) {
  const hubCalls = []
  const toolCalls = []
  const registered = []
  const tool = typeof status === 'string' ? { check: 'index: b1\n', status } : status
  on('session.start', () => ({ cwd: '/work' }))
  on('session.attach', ($, e) => ({ clientId: e.clientId }))
  on('session.surfaces', () => ({ value: [...surfaces] }))
  on('command.register', ($, e) => { registered.push(e.name); return { value: undefined } })
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('process.run', ($, e) => {
    const command = e.argv.slice(1).join(' ')
    toolCalls.push(command)
    if (e.argv[1] === 'status') return { value: { exitCode: 0, stdout: tool.status, stderr: '' } }
    if (command === 'sync --check') return { value: { exitCode: 0, stdout: tool.check, stderr: '' } }
    if (e.argv[1] !== 'hub') return { value: { exitCode: 0, stdout: 'index: b1\n', stderr: '' } }
    hubCalls.push(e.argv)
    return hubAdd()
  })
  return { hubCalls, toolCalls, registered }
}

// start fires session.start over those stubs, with what a session on that roster carries at its start.
async function start($, on, hubAdd, status = 'index: b1\n', surfaces = ['terminal']) {
  const calls = stubs(on, hubAdd, status, surfaces)
  await $.session.start(surfaces[0] === 'terminal' ? TERMINAL_START : NO_SURFACE_START)
  return calls
}

test('the address in the plugin\'s setting is added as an editable hub by the plugin\'s own shim', { options: { hub_address: ' ' + ADDRESS + ' ' } }, async ($, on) => {
  const { hubCalls } = await start($, on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }))
  expect(hubCalls.length).toBe(1)
  expect(hubCalls[0][0]).toMatch(/\/bin\/ctx$/)
  // No visibility or confirm flag: the tool makes a git hub team-visible and asks before sharing.
  expect(hubCalls[0].slice(1)).toEqual(['hub', 'add', 'git@gitlab.com:acme/shared-notes.git', '--editable'])
  const pane = await $.ui.mount(PANE)
  expect(await pane.find({ type: 'Text', text: /joined shared hub shared-notes/ })).toBeDefined()
  await pane.unmount()
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /not joined/ })).toBeUndefined()
  await band.unmount()
})

// The background sync holds the tool's lock while it fetches every hub; a join started after it waits for
// that lock and can run out its time limit with the hub already saved.
test('the join runs before the session\'s background sync starts', { options: { hub_address: ADDRESS } }, async ($, on) => {
  const { toolCalls } = await start($, on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }))
  expect(toolCalls.slice(0, 2)).toEqual(['hub add git@gitlab.com:acme/shared-notes.git --editable', 'sync --no-views --background'])
  expect(toolCalls.filter((c) => c === 'sync --no-views --background').length).toBe(1)
})

test('an unset setting adds nothing', async ($, on) => {
  const { hubCalls } = await start($, on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }))
  expect(hubCalls).toEqual([])
})

test('a setting of spaces adds nothing', { options: { hub_address: '   ' } }, async ($, on) => {
  const { hubCalls } = await start($, on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }))
  expect(hubCalls).toEqual([])
})

test('a hub that is already registered is left alone without a word', { options: { hub_address: ADDRESS } }, async ($, on) => {
  await start($, on, () => ({ value: { exitCode: 0, stdout: ALREADY, stderr: '' } }))
  const pane = await $.ui.mount(PANE)
  expect(await pane.find({ type: 'Text', text: /shared hub/ })).toBeUndefined()
  await pane.unmount()
})

test('a host that refuses git\'s sign-in is named in the band and the feed, and the session still starts', { options: { hub_address: ADDRESS } }, async ($, on) => {
  const { registered } = await start($, on, () => ({ value: { exitCode: 1, stdout: '', stderr: REFUSED } }))
  expect(registered).toEqual(['ctx'])
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · shared hub not joined: no git sign-in for gitlab\.com · pointers 0/ })).toBeDefined()
  await band.unmount()
  const pane = await $.ui.mount(PANE)
  expect(await pane.find({ type: 'Text', text: /shared hub not joined: no git sign-in for gitlab\.com$/ })).toBeDefined()
  await pane.unmount()
})

test('a host whose key ssh did not accept is named in the band without the address', { options: { hub_address: ADDRESS } }, async ($, on) => {
  await start($, on, () => ({ value: { exitCode: 1, stdout: '', stderr: HOST_KEY } }))
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · shared hub not joined: ssh did not accept the host key of gitlab\.com · pointers 0/ })).toBeDefined()
  await band.unmount()
})

test('a repository without the branch says so in the band and names the flag that joins it', { options: { hub_address: ADDRESS } }, async ($, on) => {
  await start($, on, () => ({ value: { exitCode: 1, stdout: '', stderr: NO_BRANCH } }))
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · shared hub not joined: it has no branch main; join it with ctx hub add --branch · pointers 0/ })).toBeDefined()
  await band.unmount()
})

test('a join that worked clears the note an earlier refusal left', { options: { hub_address: ADDRESS } }, async ($, on) => {
  let answer = { value: { exitCode: 1, stdout: '', stderr: REFUSED } }
  await start($, on, () => answer)
  answer = { value: { exitCode: 0, stdout: ADDED, stderr: '' } }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/work' })
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /not joined/ })).toBeUndefined()
  await band.unmount()
})

test('a join that outlasts its time limit says so, and the session still starts', { options: { hub_address: ADDRESS } }, async ($, on) => {
  // The stub rejects, as process.run does for a command still running at its time limit.
  const { registered } = await start($, on, () => { throw new Error('timed out') })
  expect(registered).toEqual(['ctx'])
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · shared hub not joined yet: adding it took too long · pointers 0/ })).toBeDefined()
  await band.unmount()
})

// Claude Code asks for an optional setting at no install, so the mod says once, at the first session, how
// to join a shared hub. It is said to a person whose setting is empty and who has no team hub, and
// mock.store stands in for the plugin's store, which outlives a session.
test('a person with no shared hub is told once how to join one, in the band and the feed', async ($, on) => {
  mock.store(on)
  const { hubCalls } = await start($, on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }), STATUS_NO_TEAM_HUB)
  expect(hubCalls).toEqual([])
  let band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · to join a shared hub: \/plugin configure ctx@nev-dru · pointers 0/ })).toBeDefined()
  await band.unmount()
  await $.session.start(TERMINAL_START)
  band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · pointers 0/ })).toBeDefined()
  await band.unmount()
  const pane = await $.ui.mount(PANE)
  expect(await pane.find({ type: 'Text', text: /to join a shared hub: \/plugin configure ctx@nev-dru$/ })).toBeDefined()
  await pane.unmount()
})

test('a person who already has a team hub is not told how to join one', async ($, on) => {
  mock.store(on)
  await start($, on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }), STATUS_TEAM_HUB)
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · pointers 0/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: JOIN_HINT })).toBeUndefined()
  await band.unmount()
})

test('a setting that names a hub is never answered with how to join one', { options: { hub_address: ADDRESS } }, async ($, on) => {
  mock.store(on)
  await start($, on, () => ({ value: { exitCode: 1, stdout: '', stderr: REFUSED } }), STATUS_NO_TEAM_HUB)
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · shared hub not joined: no git sign-in for gitlab\.com · pointers 0/ })).toBeDefined()
  await band.unmount()
  const pane = await $.ui.mount(PANE)
  expect(await pane.find({ type: 'Text', text: JOIN_HINT })).toBeUndefined()
  await pane.unmount()
})

// The hint is said once, so it waits for a surface a person sees.
test('a run that draws nowhere leaves the hint for the next session at a terminal', async ($, on) => {
  mock.store(on)
  const surfaces = []
  await start($, on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }), STATUS_NO_TEAM_HUB, surfaces)
  const pane = await $.ui.mount(PANE)
  expect(await pane.find({ type: 'Text', text: JOIN_HINT })).toBeUndefined()
  await pane.unmount()
  surfaces.push('terminal')
  await $.session.start(TERMINAL_START)
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · to join a shared hub: \/plugin configure ctx@nev-dru · pointers 0/ })).toBeDefined()
  await band.unmount()
})

test('a session the desktop app attaches to says the hint at the attach, once', async ($, on) => {
  mock.store(on)
  const surfaces = []
  await start($, on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }), STATUS_NO_TEAM_HUB, surfaces)
  surfaces.push('desktop')
  await $.session.attach(DESKTOP)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /^ctx · to join a shared hub: \/plugin configure ctx@nev-dru · pointers 0/ })).toBeDefined()
  await band.unmount()
  surfaces.push('mobile')
  await $.session.attach({ surface: 'mobile', clientId: 'mobile:default' })
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await pane.find({ type: 'Text', text: /to join a shared hub: \/plugin configure ctx@nev-dru$/ })).toBeDefined()
  await pane.unmount()
})

test('a surface that attached before the hubs were read gets the hint when the session start has read them', async ($, on) => {
  mock.store(on)
  stubs(on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }), STATUS_NO_TEAM_HUB, ['desktop'])
  await $.session.attach(DESKTOP)
  await $.session.start(NO_SURFACE_START)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /^ctx · to join a shared hub: \/plugin configure ctx@nev-dru · pointers 0/ })).toBeDefined()
  await band.unmount()
})

test('a surface that attached before the hubs were read does not tell a person who has a team hub', async ($, on) => {
  mock.store(on)
  stubs(on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }), STATUS_TEAM_HUB, ['desktop'])
  await $.session.attach(DESKTOP)
  await $.session.start(NO_SURFACE_START)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await pane.find({ type: 'Text', text: JOIN_HINT })).toBeUndefined()
  await pane.unmount()
})

// The first sync after an install walks every repository under the code roots before it builds an index, so
// a first session can start with no hubs to read.
test('a first session that starts before the tool has an index says the hint at the prompt that finds one', async ($, on) => {
  mock.store(on)
  on('prompt.submit', ($, e) => ({ text: e.text }))
  const tool = { check: NO_INDEX_CHECK, status: NO_INDEX_STATUS }
  await start($, on, () => ({ value: { exitCode: 0, stdout: ADDED, stderr: '' } }), tool)
  let band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · pointers 0/ })).toBeDefined()
  await band.unmount()
  tool.check = 'index: 63badd37888f2be9\n'
  tool.status = STATUS_NO_TEAM_HUB
  await $.prompt.submit({ text: 'hello' })
  band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Text', text: /^ctx · to join a shared hub: \/plugin configure ctx@nev-dru · pointers 0/ })).toBeDefined()
  await band.unmount()
})
