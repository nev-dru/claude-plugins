import { atom, read, update } from 'claude-code'
import { parseCards, distinctiveTerms, findReuse, isFailure, failureNote, isReadOnlyProbe, ctxCommand, firstRef, normalizeQuery } from './signals.js'

// Session counters shown in the band and the /ctx pane. Declared in types/index.d.ts.
const pointers = atom({ plugin: 'ctx', key: 'pointers' }, 0)
const lookups = atom({ plugin: 'ctx', key: 'lookups' }, 0)
const shown = atom({ plugin: 'ctx', key: 'shown' }, '')
const index = atom({ plugin: 'ctx', key: 'index' }, '?')
const compacted = atom({ plugin: 'ctx', key: 'compacted' }, false)
const last = atom({ plugin: 'ctx', key: 'last' }, '')
const cwd = atom({ plugin: 'ctx', key: 'cwd' }, '')
// Live-view model, JSON-encoded: feed lines, entries in play, files read, health, queries seen, turn count.
const feed = atom({ plugin: 'ctx', key: 'feed' }, '[]')
const inplay = atom({ plugin: 'ctx', key: 'inplay' }, '{}')
const files = atom({ plugin: 'ctx', key: 'files' }, '[]')
const health = atom({ plugin: 'ctx', key: 'health' }, '{}')
const queries = atom({ plugin: 'ctx', key: 'queries' }, '[]')
const turns = atom({ plugin: 'ctx', key: 'turns' }, 0)
const compactions = atom({ plugin: 'ctx', key: 'compactions' }, 0)
const primed = atom({ plugin: 'ctx', key: 'primed' }, false)
const srcUse = atom({ plugin: 'ctx', key: 'srcUse' }, '{}')
const lastRemote = atom({ plugin: 'ctx', key: 'lastRemote' }, 0)
// What the band says about a shared hub: why the one the plugin's setting names is not joined, or, once,
// how to join one; '' otherwise.
const hubNote = atom({ plugin: 'ctx', key: 'hubNote' }, '')

const FEED_CAP = 40
const INPLAY_CAP = 60
const FILES_CAP = 30

// Deterministic signals in a prompt: a file path, a Jira key, a stack trace.
const PATH_RE = /(?:^|[\s"'`(\[])((?:\.{0,2}\/)?[\w.-]+(?:\/[\w.-]+)+\.[A-Za-z0-9]+)/g
// Project keys are letters only; common technical tokens shaped like keys (SHA-256, UTF-8, RFC-7231) are excluded.
const JIRA_RE = /\b(?!(?:UTF|SHA|ISO|RFC|GPT|AES|CVE|MD|HTTP|TLS|RSA|CRC|IEEE|ECMA|RTX|GTX|ARM|X)-)[A-Z][A-Z]{1,9}-\d+\b/
// A question about team knowledge itself: what the hub holds, our conventions/decisions, project instructions.
const KNOWLEDGE_RE = /\b(context hub|knowledge hub|the hub|team (knowledge|context)|our (context|conventions?|decisions?|setup|standards?|practices?|instructions?)|project instructions?|what do we (know|have)|how do we|tell me about (the |my |our |this )?[\w.-]+ (project|repo|tool)|do you (know|remember)|what did (we|i) (decide|learn|do)|last time we|in (an|another|the) earlier session|ctx (search|get|list))\b/i
const TRACE_RE = /Traceback \(most recent call last\)|\n\s+at .+\(.+:\d+:\d+\)|panic: /

// Paths named in the prompt, made relative to the session cwd so dragged-in absolute paths still route.
function pathsIn(text, root) {
  const out = new Set()
  for (const m of String(text ?? '').matchAll(PATH_RE)) out.add(relative(m[1], root))
  return [...out].slice(0, 20)
}

// The hubs besides the main team hub, with what each covers, so the model can add --hub <name>. Descriptions are
// capped at 60 characters and the list at about 150 tokens; past that budget a hub keeps its name and count.
function hubsLine(h) {
  const main = h.main_hub || 'team'
  const list = Array.isArray(h.hubs) ? h.hubs.filter((x) => x && x.name && x.name !== main) : []
  if (list.length === 0) return ''
  const cut = (s, n) => (s.length <= n ? s : s.slice(0, n - 1) + '…')
  let budget = 600
  const parts = list.map((x) => {
    const count = x.format === 'query' ? '(query)' : String(x.notes ?? 0)
    const short = x.name + ' ' + count
    const desc = String(x.description ?? '').trim()
    if (!desc) return short
    const cov = Array.isArray(x.applies_to) && x.applies_to.length ? ' (' + x.applies_to.slice(0, 3).join(', ') + ')' : ''
    const full = x.name + ' — ' + cut(desc, 60) + cov + ' ' + count
    if (full.length <= budget) { budget -= full.length; return full }
    return short
  })
  return ' Other hubs on this machine: ' + parts.join(' · ') + ' — `ctx search` covers them too; when a question is clearly ' +
    "about one hub's scope, add `--hub <name>`. Cards show the hub in the key (personal/01M…, claude-memory:<path>); " +
    '`ctx get <key>` reads one. To file anything — about the user, a project or the team — use /ctx:promote "<what>": it picks the hub with you.'
}

// One sentence per available source (team or personal), so the model knows what else it can query.
function otherSourcesLine(h) {
  const list = Array.isArray(h.sources) ? h.sources.filter((x) => x && x.name) : []
  if (list.length === 0) return ''
  const desc = (d) => String(d ?? '').trim().replace(/\.$/, '')
  return ' Other sources (when the hub has nothing, pick by what each covers): ' +
    list.map((x) => x.name + ' (' + x.tier + ') — ' + desc(x.description)).join('; ') +
    '. Run `ctx howto <name>` for how to query one, then query it directly.'
}

// Which declared source a Bash command queries: its binary appears as a word and, when several sources
// share a binary, its `match` text appears too. Sources with a match are checked first.
function sourceFor(cmd, h) {
  const list = Array.isArray(h.sources) ? h.sources.filter((x) => x && x.name && x.command) : []
  const ordered = [...list.filter((x) => x.match), ...list.filter((x) => !x.match)]
  for (const x of ordered) {
    const bin = new RegExp('(^|[\\s/;&|$(])' + x.command.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(\\s|$)')
    if (bin.test(cmd) && (!x.match || cmd.includes(x.match))) return x.name
  }
  return null
}

function relative(p, root) {
  return root && p.startsWith(root + '/') ? p.slice(root.length + 1) : p
}

// The plugin's own shim (bin/ctx), resolved from this module's location: the mod's process does not
// have the plugin bin directory on PATH (only Claude's Bash tool does). Falls back to a bare `ctx`.
function ctxBin() {
  try {
    return decodeURIComponent(new URL('../bin/ctx', import.meta.url).pathname)
  } catch {
    return 'ctx'
  }
}
const CTX = ctxBin()

// State values are JSON strings; a corrupt value falls back so a render never throws.
// (read() is always called with the atom const itself so the mod scan can list what is read.)
function parseJSON(text, fallback) {
  try {
    const v = JSON.parse(text)
    return v === null || typeof v !== typeof fallback || Array.isArray(v) !== Array.isArray(fallback) ? fallback : v
  } catch {
    return fallback
  }
}

async function writeInplay($, inp) {
  const ids = Object.keys(inp)
  if (ids.length > INPLAY_CAP) for (const id of ids.slice(0, ids.length - INPLAY_CAP)) delete inp[id]
  await update($, inplay, () => JSON.stringify(inp))
}

async function pushFeed($, kind, text) {
  const items = parseJSON(await read($, feed), [])
  const t = new Date().toISOString().slice(11, 16)
  // The same event again (a repeated hint, the same get) bumps a count instead of adding a line.
  if (items[0] && items[0].text === text) {
    items[0] = { ...items[0], t, n: (items[0].n ?? 1) + 1 }
    await update($, feed, () => JSON.stringify(items))
    return
  }
  await update($, feed, () => JSON.stringify([{ t, kind, text }, ...items].slice(0, FEED_CAP)))
}

function resultText(result) {
  if (typeof result?.result === 'string') return result.result
  if (typeof result === 'string') return result
  try {
    return JSON.stringify(result ?? '')
  } catch {
    return ''
  }
}

function short(id) {
  const s = String(id)
  return s.includes(':') ? s.split('/').pop().replace(/\.md$/, '').slice(0, 14) : s.slice(-4)
}

async function recordFeedback($, id, verdict, note) {
  try {
    await $.process.run([CTX, 'feedback', id, verdict, '--note', note.slice(0, 160)])
  } catch {}
}

const REMOTE_EVERY_MS = 5 * 60 * 1000

// Keep this session's view of the hub current. remote: ask GitHub for a newer release (throttled) and
// install it without touching the repo. Always: a ~10 ms local check of the installed index, which also
// catches syncs and pushes made by other sessions on this machine. Returns the change, if any.
async function refreshIndex($, root, remote) {
  if (remote) {
    await update($, lastRemote, () => Date.now())
    try {
      // Fetch every git hub and rebuild the index; detached, returns at once (--check sees the result).
      await $.process.run([CTX, 'sync', '--no-views', '--background'], { timeoutMs: 5000 })
    } catch {}
  }
  let id = ''
  try {
    const r = await $.process.run([CTX, 'sync', '--check'])
    const line = r.stdout.trim()
    id = line.startsWith('index: ') ? line.slice(7) : 'missing'
  } catch {
    id = 'no ctx'
  }
  const before = String(await read($, index))
  if (id === before) {
    if (remote) {
      try {
        const r = await $.process.run([CTX, 'status', '--json', '--cwd', root])
        const text = r.stdout.trim()
        if (text.startsWith('{')) await update($, health, () => text) // personal counts and file sizes move too
      } catch {}
    }
    return null
  }
  const oldHealth = parseJSON(await read($, health), {})
  await update($, index, () => id)
  try {
    const r = await $.process.run([CTX, 'status', '--json', '--cwd', root])
    const text = r.stdout.trim()
    await update($, health, () => (text.startsWith('{') ? text : '{}'))
  } catch {
    await update($, health, () => '{"error":"ctx unavailable"}')
  }
  const newHealth = parseJSON(await read($, health), {})
  // A new build whose entries are unchanged (a code-only release, or the CI copy of a local build) is not news.
  if (oldHealth.entries_hash && oldHealth.entries_hash === newHealth.entries_hash) return null
  if (!oldHealth.entries_hash && oldHealth.active === newHealth.active && before !== '?') return null
  return { from: before, to: id, was: oldHealth.active, now: newHealth.active }
}

function since(iso) {
  const t = Date.parse(iso ?? '')
  if (!t) return ''
  const h = Math.round((Date.now() - t) / 3600000)
  return h < 1 ? '' : ' ' + (h < 48 ? h + 'h' : Math.round(h / 24) + 'd')
}

// One strip element for every hub: its note count ('q' for a query hub), and its state when it is not ok.
function hubsStrip(h) {
  const list = Array.isArray(h.hubs) ? h.hubs.filter((x) => x && x.name) : []
  if (list.length === 0) return 'hubs ?'
  return 'hubs ' + list.map((x) => x.name + ' ' + (x.format === 'query' ? 'q' : (x.notes ?? 0)) +
    (x.state && !['ok', 'query'].includes(x.state) ? ' (' + x.state + since(x.last_sync) + ')' : '')).join(' · ')
}

// A session start waits for the join, so a host that never answers costs at most this long.
const JOIN_TIMEOUT_MS = 20000

// Register the shared hub the plugin's setting names (userConfig hub_address). `ctx hub add` leaves a
// repository that is already registered alone, so this runs at every session start, and a join that failed
// is tried again at the next one. --editable lets notes be shared to the hub; as a git hub it is
// team-visible and asks before sharing. Returns { joined } or { failed }, or null when nothing changed.
async function joinSharedHub($, address) {
  let r
  try {
    r = await $.process.run([CTX, 'hub', 'add', address, '--editable'], { timeoutMs: JOIN_TIMEOUT_MS })
  } catch {
    return { failed: 'shared hub not joined yet: adding it took too long' }
  }
  if (r.exitCode === 0) {
    const added = /^added hub (\S+)/m.exec(r.stdout)
    return added ? { joined: added[1] } : null
  }
  const line = String(r.stderr || r.stdout).trim().split('\n')[0].replace(/^ctx: /, '')
  // The band and the feed cut a long line, so they get the reason alone, in its first sentence. A refused
  // sign-in is said in few words, host included, and a missing branch names the flag that joins the hub,
  // which the tool gives on its second line.
  const why = line.replace(/^could not clone \S+: /, '').split('. ')[0]
  const host = /sign-in for (\S+) is missing/.exec(why)
  const flag = /^it has no branch /.test(why) ? '; join it with ctx hub add --branch' : ''
  return { failed: 'shared hub not joined: ' + (host ? 'no git sign-in for ' + host[1] : why + flag) }
}

const JOIN_HINT = "to join a shared hub: /plugin configure ctx@nev-dru"

// Claude Code asks nobody for an optional setting, so a person with no team hub is told how to join one;
// a setting that names a hub answers for itself. $.store outlives the session and its conditional write
// lands once, so the hint is said a single time. It waits for a reading of the hubs and for a surface that
// draws: a -p or SDK run draws nowhere, and would spend the one hint unseen.
async function sayJoinHintOnce($, sharedHub) {
  if (sharedHub) return
  const h = parseJSON(await read($, health), {})
  if (!Array.isArray(h.hubs) || h.hubs.some((x) => x && x.visibility === 'team')) return
  try {
    if ((await $.session.surfaces()).length === 0) return
    if (!(await $.store.set('joinHintSaid', true, { ifVersion: 0 })).isSet) return
  } catch {
    return
  }
  await update($, hubNote, () => JOIN_HINT)
  await pushFeed($, 'hub', JOIN_HINT)
}

export function register(on, options) {
  const sharedHub = typeof options?.hub_address === 'string' ? options.hub_address.trim() : ''

  on('session.start', async ($, e, next) => {
    const root = typeof e.cwd === 'string' ? e.cwd.replace(/\/+$/, '') : ''
    await update($, cwd, () => root)
    // The join runs before the background sync starts. That sync holds the tool's lock while it fetches
    // every hub, and the join's own sync would wait behind it past the join's time limit.
    if (sharedHub) {
      const join = await joinSharedHub($, sharedHub)
      await update($, hubNote, () => join?.failed ?? '')
      if (join?.joined) await pushFeed($, 'hub', 'joined shared hub ' + join.joined)
      else if (join?.failed) await pushFeed($, 'hub', join.failed)
    }
    await refreshIndex($, root, true)
    if (!sharedHub) await update($, hubNote, () => '')
    await sayJoinHintOnce($, sharedHub)
    try {
      await $.command.register({ name: 'ctx', description: 'Live view of the team context this session uses', argumentHint: '[explain|close]' })
    } catch {}
    return next(e)
  })

  // The desktop app and VS Code attach to a session that started with no surface. Whichever comes second,
  // the attach or the session start's reading of the hubs, says the hint.
  on('session.attach', async ($, e, next) => {
    await sayJoinHintOnce($, sharedHub)
    return next(e)
  })

  on('prompt.submit', async ($, e, next) => {
    await update($, turns, (n) => n + 1)
    const extra = []
    const due = Date.now() - (await read($, lastRemote)) > REMOTE_EVERY_MS
    const change = await refreshIndex($, await read($, cwd), due)
    // The first sync after an install holds the tool's lock while it walks every repository under the code
    // roots, so a session can start with no index to read the hubs from; the reading then comes at a prompt.
    if (change) await sayJoinHintOnce($, sharedHub)
    if (change && (await read($, primed))) {
      const delta = typeof change.now === 'number' && typeof change.was === 'number' ? change.now - change.was : null
      await pushFeed($, 'sync', 'index ' + change.from.slice(0, 7) + ' → ' + change.to.slice(0, 7) + (delta !== null ? ' (' + (delta >= 0 ? '+' : '') + delta + ' entries)' : ''))
      extra.push('Team hub updated during this session: ' + (change.now ?? '?') + ' active entries (was ' + (change.was ?? '?') + '). Results from earlier searches may be stale; search again if they mattered.')
      $.ui.invalidate('ui.render')
    }
    // Standing pointer, once per session and again after compaction: installing the plugin is all it
    // takes for the model to know the hub exists and when to search it (no AGENTS.md line needed).
    if (!(await read($, primed))) {
      const h = parseJSON(await read($, health), {})
      const others = Array.isArray(h.hubs) && h.hubs.some((x) => x && x.visibility !== 'team' && ((x.notes ?? 0) > 0 || x.format === 'query'))
      if (!h.error && (h.active > 0 || others)) {
        const scopes = Object.entries(h.scopes ?? {}).sort((a, b) => b[1] - a[1]).map(([k, n]) => k + ' ' + n).join(', ')
        const team = h.active > 0
          ? 'Team knowledge hub (ctx): ' + h.active + ' active entries — ' + scopes + '. ' +
            'Reviewed decisions, conventions, gotchas and runbooks live there, not in this repo. '
          : 'Context hubs (ctx): '
        extra.push(team +
          'Before answering about conventions, decisions, setup, project instructions, "our context", or a project, a tool, the user or earlier work, run `ctx search "<question>"` before reading files (or `ctx list` to see everything), then `ctx get <key>`.' +
          hubsLine(h) + otherSourcesLine(h))
        await update($, primed, () => true)
        await pushFeed($, 'pointer', 'hub pointer injected (' + (h.active ?? 0) + ' entries)')
      }
    } else if (KNOWLEDGE_RE.test(String(e.text ?? ''))) {
      extra.push('This reads as a question the context layers may answer (team hub, project catalog, personal layer, Claude memory from other projects): run `ctx search "<question>"` before reading files.')
      await pushFeed($, 'hint', 'hint: team-knowledge question → ctx search')
    }
    const root = await read($, cwd)
    const named = pathsIn(e.text, root)
    if (named.length > 0) {
      try {
        const r = await $.process.run([CTX, 'route', '--files', ...named])
        if (r.exitCode === 0 && r.stdout.trim() !== '') {
          // Each pointer is injected once per session (reset after compaction).
          const seen = new Set((await read($, shown)).split('\n').filter(Boolean))
          const fresh = r.stdout.trim().split('\n').filter((l) => !seen.has(l))
          if (fresh.length > 0) {
            extra.push('Team knowledge for files named in this prompt (fetch with ctx get):\n' + fresh.join('\n'))
            await update($, shown, () => [...seen, ...fresh].join('\n'))
            await update($, pointers, (n) => n + fresh.length)
            await update($, last, () => fresh.join('\n'))
            const inp = parseJSON(await read($, inplay), {})
            for (const c of parseCards(fresh.join('\n'))) if (!inp[c.id]) inp[c.id] = { title: c.title, how: 'offered', reused: false, suspect: false, terms: [] }
            await writeInplay($, inp)
            await pushFeed($, 'pointer', 'pointer ×' + fresh.length + ' ← ' + named.slice(0, 2).join(', ') + (named.length > 2 ? ' …' : ''))
            $.ui.invalidate('ui.render')
          }
        }
      } catch {}
    }
    // Deterministic source hints (spec §4): a Jira key or a stack trace names a source or a search; no process is spawned.
    if (JIRA_RE.test(e.text)) {
      extra.push('A Jira key appears in this prompt. If a Jira source is declared (`ctx sources`), run `ctx howto jira` for the query syntax, then query Jira directly.')
      await pushFeed($, 'hint', 'hint: Jira key → ctx howto jira')
    }
    if (TRACE_RE.test(e.text)) {
      extra.push('A stack trace appears in this prompt. Search team knowledge with the exact error string: `ctx search "<error string>"`.')
      await pushFeed($, 'hint', 'hint: stack trace → ctx search "<error>"')
    }
    if (extra.length === 0) return next(e)
    return next({ ...e, context: [...(e.context ?? []), ...extra] })
  })

  // One tool.call hook. Bash `ctx search|get` output is read after the tool runs (await next); other ctx
  // commands are never scored; file reads are listed and routed once; edits and commands are checked for
  // reuse of a fetched entry's terms, and a failing (non-probe) command that used a term marks it suspect.
  on('tool.call', async ($, e, next) => {
    const tool = e.tool
    const cmd = tool === 'Bash' ? String(e.command ?? e.input?.command ?? '') : ''
    const c = tool === 'Bash' ? ctxCommand(cmd) : null
    if (c) {
      if (c.sub === 'related' || c.sub === 'howto') await update($, lookups, (n) => n + 1)
      if (c.sub !== 'search' && c.sub !== 'get') return next(e)
      await update($, lookups, (n) => n + 1)
      const result = await next(e)
      const text = resultText(result)
      const cards = parseCards(text)
      const inp = parseJSON(await read($, inplay), {})
      if (c.sub === 'search') {
        const q = normalizeQuery(c.rest)
        const qs = parseJSON(await read($, queries), [])
        const again = qs.includes(q)
        await update($, queries, () => JSON.stringify([...qs, q].slice(-30)))
        for (const card of cards) {
          const prev = inp[card.id] ?? { reused: false, suspect: false, terms: [] }
          inp[card.id] = { ...prev, title: card.title, how: prev.how === 'used' ? 'used' : 'found' }
        }
        await pushFeed($, 'search', (again ? 're-search ' : 'search ') + JSON.stringify(q) + ' → ' + (cards.map((x) => short(x.id)).join(' ') || 'nothing'))
      } else {
        // A get that printed no card (bad id, no index) marks nothing.
        const id = cards[0]?.id ?? (cards.length ? null : null)
        if (id) {
          const prev = inp[id] ?? { reused: false, suspect: false }
          inp[id] = { ...prev, title: cards[0].title, how: 'used', terms: distinctiveTerms(text) }
          await pushFeed($, 'get', 'get ' + short(id) + (/--section/.test(c.rest) ? ' §' : /--full/.test(c.rest) ? ' (full)' : ''))
        } else if (/^---\n/.test(text) || /^(ctx: )?no /.test(text) === false && text.trim()) {
          // A personal entry, project map or memory file: shown raw, without a card line.
          const title = (/^title: '?([^'\n]+)'?$/m.exec(text) || /^name: (.+)$/m.exec(text) || [])[1] || c.rest.split(/\s+/)[0].split('/').pop()
          await pushFeed($, 'get', 'get personal ' + title)
        } else {
          await pushFeed($, 'get', 'get ' + (firstRef(c.rest) ? short(firstRef(c.rest)) : '?') + ' → no entry')
        }
      }
      await writeInplay($, inp)
      $.ui.invalidate('ui.render')
      return result
    }
    if (tool === 'Bash' && !isReadOnlyProbe(cmd)) {
      const src = sourceFor(cmd, parseJSON(await read($, health), {}))
      if (src) {
        await update($, srcUse, (v) => {
          const m = parseJSON(v, {})
          m[src] = (m[src] ?? 0) + 1
          return JSON.stringify(m)
        })
        await pushFeed($, 'source', 'source ' + src + ' ← ' + cmd.slice(0, 60))
        try {
          await $.process.run([CTX, 'feedback', 'source:' + src, 'used', '--note', cmd.slice(0, 160)])
        } catch {}
        $.ui.invalidate('ui.render')
        return next(e)
      }
    }
    if (tool === 'Read' || tool === 'Grep' || tool === 'Glob') {
      const root = await read($, cwd)
      const p = relative(String(e.file_path ?? e.path ?? e.input?.file_path ?? e.input?.path ?? ''), root)
      if (p) {
        const list = parseJSON(await read($, files), [])
        const known = list.find((f) => f && f.path === p)
        let count = known ? known.pointers : 0
        if (!known) {
          try {
            const r = await $.process.run([CTX, 'route', '--files', p])
            const cards = parseCards(r.stdout)
            count = cards.length
            if (count) {
              const inp = parseJSON(await read($, inplay), {})
              for (const card of cards) if (!inp[card.id]) inp[card.id] = { title: card.title, how: 'offered', reused: false, suspect: false, terms: [] }
              await writeInplay($, inp)
            }
          } catch {}
        }
        await update($, files, () => JSON.stringify([{ path: p, pointers: count }, ...list.filter((f) => f && f.path !== p)].slice(0, FILES_CAP)))
        await pushFeed($, 'read', tool.toLowerCase() + ' ' + p + (count ? ' (' + count + ' pointer' + (count > 1 ? 's' : '') + ')' : ''))
        $.ui.invalidate('ui.render')
      }
      return next(e)
    }
    if (tool === 'Edit' || tool === 'Write' || tool === 'Bash') {
      // grep/ls/cat/diff and friends check an entry rather than apply it: neither reuse nor suspect.
      if (tool === 'Bash' && isReadOnlyProbe(cmd)) return next(e)
      const inputText = tool === 'Bash' ? cmd : String(e.new_string ?? e.content ?? e.input?.new_string ?? e.input?.content ?? '')
      const inp = parseJSON(await read($, inplay), {})
      // Every fetched entry whose term appears is credited, so ranking does not depend on fetch order.
      const hits = []
      for (const [id, v] of Object.entries(inp)) {
        if (!v || v.how !== 'used') continue
        const term = findReuse(v.terms, inputText)
        if (term) hits.push({ id, term })
      }
      if (hits.length === 0) return next(e)
      const result = await next(e)
      const text = resultText(result)
      const failed = tool === 'Bash' && isFailure(text)
      const edited = tool !== 'Bash' && isFailure(text) // an Edit whose result reports failure did not apply the entry
      if (edited) return result
      for (const hit of hits) {
        if (failed) {
          inp[hit.id].suspect = true
          const note = failureNote(text)
          await pushFeed($, 'suspect', 'suspect ' + short(hit.id) + ' ← ' + note)
          await recordFeedback($, hit.id, 'suspect', note)
        } else if (!inp[hit.id].reused) {
          inp[hit.id].reused = true
          await pushFeed($, 'reuse', 'reuse ' + short(hit.id) + ' ← ' + hit.term)
          await recordFeedback($, hit.id, 'reused', hit.term + ' in ' + tool)
        }
      }
      await writeInplay($, inp)
      $.ui.invalidate('ui.render')
      return result
    }
    return next(e)
  })

  on('session.compact', async ($, e, next) => {
    await update($, compacted, () => true)
    await update($, compactions, (n) => n + 1)
    await update($, primed, () => false)
    await update($, shown, () => '')
    await pushFeed($, 'compact', 'compacted')
    return next(e)
  })

  on('command.run', { command: 'ctx' }, async ($, e) => {
    const arg = (e.args || '').trim()
    if (arg === 'explain') {
      try {
        const r = await $.process.run([CTX, 'report', '--session', 'current'])
        return { text: r.stdout.trim() || 'ctx report: no calls this session' }
      } catch (err) {
        return { text: 'ctx report unavailable: ' + String(err) }
      }
    }
    if (arg === 'close') {
      try {
        await $.ui.close({ id: 'ctx' })
      } catch {}
      return {}
    }
    await $.ui.open({ id: 'ctx', title: 'ctx', rows: 10, columns: 60, focus: true, closeOnEscape: true })
    return {}
  })

  // The band: one dim line above the prompt. Other mods' AbovePrompt content is kept (next(e)) and ours is added under it.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const { Box, Text } = $.ui.resolve(e)
    const theirs = await next(e)
    const p = await read($, pointers)
    const l = await read($, lookups)
    const i = await read($, index)
    const f = (parseJSON(await read($, feed), [])).length
    const used = Object.values(parseJSON(await read($, inplay), {})).filter((v) => v && v.how === 'used').length
    const t = await read($, turns)
    const c = (await read($, compacted)) ? ' · compacted' : ''
    const nudge = t >= 5 && (l >= 1 || p >= 1) ? ' · lessons? /ctx:promote' : ''
    // First, so a narrow terminal cuts the counters and not the reason.
    const note = await read($, hubNote)
    const line = Text({ dimColor: true, wrap: 'truncate', children: ['ctx · ' + (note ? note + ' · ' : '') + 'pointers ' + p + ' · used ' + used + ' · feed ' + f + ' · index ' + String(i).slice(0, 7) + c + nudge] })
    return Box({ flexDirection: 'column', children: [theirs, line] })
  })

  // The pane: two fixed lines (status, one strip across every layer), entries in play when there are any,
  // then the newest feed events. Empty sections are omitted.
  on('ui.render', { component: 'Pane' }, async ($, e, next) => {
    if (e.requestId !== 'ctx') return next(e)
    const { Box, Text } = $.ui.resolve(e)
    const rows = e.props?.scroll?.bodyRows ?? 10
    const items = parseJSON(await read($, feed), []).filter(Boolean)
    const inp = parseJSON(await read($, inplay), {})
    const fl = parseJSON(await read($, files), []).filter((f) => f && f.path)
    const h = parseJSON(await read($, health), {})
    const i = String(await read($, index))
    const su = parseJSON(await read($, srcUse), {})
    const nComp = await read($, compactions)
    const line = (s) => Text({ wrap: 'truncate', children: [String(s)] })
    const dim = (s) => Text({ dimColor: true, wrap: 'truncate', children: [String(s)] })
    const k = (n) => (n >= 1000 ? (n / 1000).toFixed(1) + 'k' : String(n ?? '?'))

    const entries = Object.entries(inp).filter(([, v]) => v && typeof v === 'object')
    const used = entries.filter(([, v]) => v.how === 'used').length
    const found = entries.filter(([, v]) => v.how === 'found' || v.how === 'used').length
    const head = h.error
      ? 'ctx · index missing · ' + h.error
      : 'ctx · index ' + i.slice(0, 7) + ' · ' + (h.index_age_days ?? '?') + 'd · ' + (h.active ?? h.doc_count ?? '?') + ' entries · review due ' + (h.review_due ?? 0) +
        (nComp ? ' · compacted ×' + nComp : '')
    const srcs = Array.isArray(h.sources) ? h.sources.filter((x) => x && x.name) : []
    const strip = [
      'L1 ' + k(h.l1_tokens) + (h.local_claude_tokens ? ' + local ' + k(h.local_claude_tokens) : ''),
      'global ' + k(h.global_claude_tokens ?? 0),
      'L2 ' + (h.l2_rules ?? 0) + ' rules',
      'L3 ' + used + ' used/' + found + ' found',
      'L5 ' + (srcs.length ? srcs.map((x) => x.name + ' ' + (su[x.name] ?? 0)).join(' ') : 'none'),
      'L6 MEMORY ' + (h.memory_lines ?? '?') + '/60',
      hubsStrip(h),
      'L7 ' + fl.length + (fl.length === 1 ? ' file' : ' files'),
    ].join(' · ')

    const mark = (v) => (v.suspect ? '✗ suspect' : v.reused ? '✓ reused' : v.how)
    const order = { used: 0, found: 1, offered: 2 }
    const inLines = entries
      .sort((a, b) => (b[1].reused || b[1].suspect ? 1 : 0) - (a[1].reused || a[1].suspect ? 1 : 0) || (order[a[1].how] ?? 3) - (order[b[1].how] ?? 3))
      .slice(0, 4)
      .map(([id, v]) => line(mark(v).padEnd(9) + ' ' + short(id) + '  ' + (v.title || id)))

    const feedRows = Math.max(2, rows - 2 - inLines.length)
    const feedLines = items.length
      ? items.slice(0, feedRows).map((x) => dim((x.t ?? '') + ' ' + (x.text ?? '') + (x.n > 1 ? ' ×' + x.n : '')))
      : [dim('no activity yet · /ctx explain for the report · Esc closes')]

    return Box({ flexDirection: 'column', children: [line(head), dim(strip), ...inLines, ...feedLines] })
  })
}
