import { expect, test } from 'claude-code/testing'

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

const PANE = { plugin: 'ctx', component: 'Pane', requestId: 'ctx', surface: 'terminal', viewport: { columns: 120, rows: 40 },
  props: { title: 'ctx', isFocused: true, bodyColumns: 60, placement: 'inline', scroll: { offset: 0, bodyRows: 10 }, view: {} } } as const
const BAND = { plugin: 'ctx', component: 'AbovePrompt', requestId: 'One instance', surface: 'terminal', viewport: { columns: 120, rows: 40 },
  props: { hasSurvey: false, isWorking: false, maxRows: 3, bodyColumns: 100, scroll: { offset: 0, bodyRows: 3 }, view: {} } } as const

// start fires session.start with the tool stubbed: `hub add` gets the given answer, every other call an
// index line. It returns the hub commands the mod ran, every tool command in the order it ran, and the
// commands it registered.
async function start($, on, hubAdd) {
  const hubCalls = []
  const toolCalls = []
  const registered = []
  on('session.start', () => ({ cwd: '/work' }))
  on('command.register', ($, e) => { registered.push(e.name); return { value: undefined } })
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('process.run', ($, e) => {
    toolCalls.push(e.argv.slice(1).join(' '))
    if (e.argv[1] !== 'hub') return { value: { exitCode: 0, stdout: 'index: b1\n', stderr: '' } }
    hubCalls.push(e.argv)
    return hubAdd()
  })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/work' })
  return { hubCalls, toolCalls, registered }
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
