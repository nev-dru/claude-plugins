---
name: promote
description: Review this session for durable lessons and corrections (no argument), or file one piece of context (with an argument). Routes each one to the right place — a hub (the team hub, a project hub, a topic hub or the personal hub), repo docs, or the CLAUDE.md files — and publishes confirmed hub notes. Also takes back a note that still waits to reach its hub. Use when the user says "add this to my project context", "save this to <hub>", "remember this for the team", "take that note back", or asks to promote, file, record or withdraw something.
allowed-tools: Bash(ctx *) Bash(ctx-promote *) Bash(date *) Read Edit(~/.config/ctx/**) Write(~/.config/ctx/**) Edit(./docs/**) Write(./docs/**) Edit(./AGENTS.md)
---
The user is here: they pick the rows and confirm what is shared.

Hub writes go through `ctx place` (which hub, its format, the scans) and `ctx-promote` (git). `ctx place session` prints this session's folder: `items.json` and `plan.json` go there; `ctx-promote cleanup` clears it.

```
ctx place signals                                    # reads <session>/items.json: per item, candidate hubs and their facts
ctx-promote start <hub>                              # per git hub you will write: prints the checkout to write into
ctx place apply --dir <hub>=<checkout> …             # reads <session>/plan.json: writes each row, all or nothing
ctx-promote commit <hub> <checkout> "<message>"      # scans, validates, commits only what apply wrote
ctx-promote publish <hub> <checkout> main            # push; when a teammate pushed first, fetches, replays and pushes again; opens a request where the hub takes no direct push
ctx-promote resolve <hub> <id> top|theirs|dispute    # the user's answer when publish or push stops with status 3 (step 7)
ctx-promote cleanup <hub> <checkout>                 # always, per hub started, also when you stop early
ctx pending [--hub <hub>] [--json]                   # every commit not on its hub yet: why it waits, what clears it
ctx-promote drop <hub> <commit>                      # a waiting commit's text and the answers that take it back; changes nothing
ctx-promote drop <hub> <commit> here|host            # the user's answer (see "Take back a note")
```

`ctx pending` also lists a note that another session committed and has not pushed. That session may be open and asking the user, so run the `ctx-promote publish` command listed there only on the user's yes.

It lists notes that wait in a read-only hub too. The commands it prints for them, to push and to take back, first make the hub editable and leave it so. The user made it read-only, so run them only on the user's yes.

When it says that ctx cannot list some commits, notes wait there although it names none: git has no copy of the hub's branch to compare them with. Run the `ctx sync` command it prints and list again. If the line is still there, tell the user why and ask which branch the hub has on its host, then `ctx hub set <hub> branch=<name>`.

When it says that a note may wait where ctx cannot list it, git cannot read a session's checkout. Tell the user why and which folder, and show them the notes in it that the hub lacks. File one again only when they want it, and delete the folder only on their yes: it can hold the only copy.

## With an argument: file one item
`/ctx:promote <what>` — one candidate: route it (step 4), then step 5 with a one-row list (or the other destination step 4 names).

## Take back a note that waits
When the user no longer wants a note that is not on its hub yet, or its request was closed without merging:
1. `ctx pending` shows the commit. When more than one could be meant, ask which.
2. `ctx-promote drop <hub> <commit>` changes nothing. Show the user its output as printed: the whole text, why it waits, and each answer with what it does.
3. Ask which answer they want, `here` or `host`, or to keep the note. Offer only the answers it printed. Only the user's own words after they saw the text are an answer: never pick one for them, also when they already asked to drop the note. `host` deletes or changes a branch on the host, so it needs their yes to that.
4. Run the answer and tell them the lines it prints. When it says that nothing was dropped, tell them why and ask again.

For a hub folder the user works in, the command prints git commands in place of answers: run them only on the user's yes. For a note its session never pushed, it prints two commands: run them only on the user's yes and once that session is over, because they remove its checkout. A note already on the hub is not taken back here: file a `supersede` or a `dispute` row (step 8).

## Without an argument: review this session
1. List what this session used: `ctx report --session current`. Note entries marked suspect or wrong, and the zero-result searches (missing entries).
2. Scan the conversation and `MEMORY.md` for durable lessons: a decision made, a gotcha hit twice, a convention someone stated, a runbook step that was missing, research done this session (it belongs in a dated `docs/research/` file; its conclusions are candidates), and things the user said about themselves or how they work. Keep team and personal items in separate lists.
2b. `ctx learn session` reads this session's own record, with no model, for a repair: a check that failed, then passed after code changed and the check did not, with nothing changed after it. A pass with no change between is a flaky check and is not listed, and neither is a check whose command goes on after it (`make check; git status`), which hides its result. Each repair it prints (`check` is the command, `failed` what the failing run printed, `files` what changed before it passed) is a candidate: write what to check, when it applies and when it does not, from what this session saw. Its reason in the list names the check and each changed file by its path, also when the note itself speaks in general terms: `— make check failed, then passed after src/limits.py changed`. The user can then see what it rests on. `{"repairs":[]}` means it found none.
3. Propose every durable candidate — there is no count limit. Durable means another session (or teammate) would act differently because of it; drop one-off facts. For each, search first (`ctx search "<its title>"`): a matching note makes the candidate an update to it. Present one numbered list grouped by destination, one line each with the reason and a ★ on the ones you recommend; hub rows have the form in step 5d. Stop and let the user reply (step 5d).
4. Route each candidate with the intake guide: read `intake.md` next to this skill (decision table first, layer details when unsure). Hub layers: the team hub (row 9), a project hub (row 5a), the personal hub (rows 4c, 8b). Other destinations:
   - **Repo docs** (step 6), and, only after the user confirms the exact line, the **global `~/.claude/CLAUDE.md`** or the repo's **`CLAUDE.local.md`**.
   - Say what to do instead for the rest: L7 → leave it in the plan/MR; enforcement → propose the deny rule or hook; L1 → propose the exact AGENTS.md line; L4 → propose the skill; L5 → leave it in the source system; L6 → leave it in Claude's project memory; customer data or restricted information → reject.
   - **An item that holds a secret** (a token, a password, a private key) gets its row like any other, also when it holds nothing else: the user decides what happens to it (step 5d). Route it by the rest of its words. Its text goes into `items.json` as the user gave it, value included, because the scan blocks only what it reads; that folder is private and step 9 clears it. Keep the value out of titles, searches, the list and commit messages. When the destination is not a hub, leave the value out and say so.
4b. Upkeep: read `~/.claude/CLAUDE.md` and the repo's `CLAUDE.local.md` (if present) and apply the checklist in `intake.md` ("Upkeep of the instruction files"). Show each proposal as an exact diff with its reason; apply only the ones the user confirms.
5. **Hub step**, for every candidate whose layer is a hub:
   a. Write `<session>/items.json`: `[{"key": "3", "layer": "team|project|personal", "title": "…", "summary": "<for a hub whose notes have one>", "text": "the full text you would file", "refs": ["jira:ORB-412", "repo:orbit-sync"], "origin": "conversation | <note key> | <url>"}]`. `refs` are the tickets, repos and components the item names. The flags hold only for these words: when the note you write in step e has another title, summary or body, put its words in `items.json`, run `ctx place signals` again, and show the user any new flag before you apply.
   b. `ctx place signals`. Per item, pick one hub from `guess_pool`, the note's home, using each candidate's `belongs` (for `intake.md: …`, that section of intake.md), `applies_to` matches, `similar` notes (a close match may mean an update), `cwd_inside` and `read_this_session`. Nothing fits → `fallback`, shown as `(no match, default)`; a weak guess → `(weak match)`. The personal hub's `belongs` covers every personal item, so it is no fit by itself: an item that lands there because no other hub fits is a `(no match, default)` row, unless the user named that hub. Never suggest creating a hub. When the user names two hubs for one item, ask which of them is its home, and say that everyone who has that hub finds the note. Do not offer a second note in the other hub: it goes stale when the first is edited.
   c. Flags: ⛔ for each `scan` hit of the chosen hub, whatever you think of the value (rule and line; for a `hidden` hit also its `excerpt`, the code points of characters nobody can see); ⚠ `widens from private` when that candidate's `widens` is true; ⚠ with a one-line reason for anything you judge sensitive (customer data, a teammate's personal details, content from a restricted source); ✋ when its `confirm` is `every-change`. You may add ⚠; you never remove a ⛔. A secret you see and `scan` does not name, such as a password in plain words: put `<redacted>` in its place in `items.json`, run `ctx place signals` again and flag the row `⚠ secret taken out`.
   d. Each hub row is one line, `N. ★ <title> → <hub> <match> <flags> — <reason>`, with `<match>` and `<flags>` in the words of steps b and c:
      ```
      1. ★ Retry budget is 7 attempts → orbit — decided today, no note has it
      2. ★ Figma spacing tokens → personal (no match, default) — no hub is about design
      3. SQLITE_BUSY needs busy_timeout → team ⚠ widens from private — the text is in your own note
      4. Orbit token rotation → orbit ⛔ secret (generic-api-key, line 4) — the steps are worth keeping, the token is not
      5. Release checklist owner → orbit ✋ confirm — orbit wants a pick for every change
      ```
      A ⛔ row stands in this list with its hub, not under a heading of its own, and its reason names the reply you would give. Replies:
      - `go` or `★`: every row with no ⛔, no widen, no ✋ and no ⚠ on a team-visibility hub.
      - A selection (`1,3,5-9`) or `all`: those rows; it is also the explicit pick a ✋ row needs. It never accepts a ⛔, a ⚠ or a widen.
      - `yes N`: accepts row N's ⚠ or widen, and gives a ✋ row its explicit pick. Only the user's own words count; never infer it.
      - `N → hub`: change the row's hub. For two hubs, ask for the home (step b).
      - `redact N`: put the row's hit fingerprints in `redact` (a secret becomes `<redacted>`, hidden characters are taken out). `allow N <reason>`: a false positive; put `{fingerprint, reason}` in `allows` (the reason goes into the commit). Only on the user's own words. `drop N`.
      - `show N`: print the row's exact text, then ask again.
      - **Never skip a row silently.** After every reply, print one line that starts with `Skipped:` and names each hub row the reply left out, its flag and the replies that take it: `Skipped: 3 ⚠ widens from private (yes 3) · 4 ⛔ secret (redact 4 / allow 4 <reason> / drop 4) · 5 ✋ needs a pick (yes 5)`. Then ask again. Go on to step e when every row is accepted or dropped, or the user says `done` (the rest are dropped; say which).
   e. Write `<session>/plan.json`, one row per accepted item: `[{"key": "3", "op": "new|update|supersede|dispute", "target": "<key, for update, supersede and dispute>", "origin": "<the item's origin from signals>", "copies": [{"hub": "orbit", "kind": "<a kind that hub has>", "title": "…", "body": "…", "fields": {…}}], "picked": <true only when the user named the row: yes N, a selection or all>, "widen_ok": <true only when the user's own yes N accepted this row's widen from private>, "redact": [], "allows": []}]`. `copies` holds exactly one: ctx refuses a row for two hubs. Write it in its hub's own style: a team entry is terse and machine-independent (intake.md, L3; `fields`: `summary` ≤300 characters, `owners`, `applies_to`, `sources` as kinds.yaml requires); a project or topic hub follows its HUB.md (`ctx hub show <hub> --field root`, then read its HUB.md: folders, required fields, filing rules); personal: `summary`.
   f. For each git hub in the plan, `ctx-promote start <hub>` prints its checkout. Run `ctx place apply --dir <hub>=<checkout> …` (a `--dir` for each managed clone; the user's own checkouts need none). Refused rows say why: fix the plan or ask, then apply again. Never edit hub files by hand.
6. Repo docs: add the fact to the matching file under the repo's `docs/` (create `docs/<topic>.md` if none fits), and if the file is new, add one line to AGENTS.md: `- <topic>: docs/<topic>.md (read when <trigger>)`. Leave the change uncommitted for the user's next commit.
7. Publish each git hub apply wrote: `ctx-promote commit <hub> <checkout> "promote: <n> notes — <titles>"`, then:
   - By `ctx hub show <hub> --field confirm`: `never` or `every-change` → `ctx-promote publish <hub> <checkout> main`; `before-sharing` (the default for team hubs) → ask once at the end, `push <hub> (<n> notes)?` with the titles, publish on yes; on no, say the commit waits and `ctx-promote push <hub>` sends it later (`ctx status` lists it). Print each SHA.
   - **A hub that takes no direct push.** When the host protects the hub's branch, or its `HUB.md` says `publish: request`, `publish` and `push` put the commit on a branch of the user's own and open a request for it, with no further question: the user's confirm above covers it. They exit 0 and print what happened: `pushed <sha> to branch <branch>, not to main: …`, then `opened merge request <address>` or `opened pull request <address>`, or the address that opens one, or only the branch name on a host ctx cannot open a request on. Tell the user those lines as printed, and never say the note is on the hub: it is in a request until someone merges it. `ctx status` lists it until then.
   - **Status 3: a note changed on the hub and in this commit.** Nothing was pushed, merged or dropped; the commit is kept. `publish` printed JSON: `conflicts`, each with `id`, `note` (its path), `theirs` (the hub's text now, last changed by `theirs_by`), `mine` (this user's text) and `answers`. For each one, show the user the note's path and both texts, or what differs between them, and ask which of its `answers` they want:
     - `top`: put my edit on top of theirs. The note reads as mine; theirs stays in the hub's history.
     - `theirs`: keep theirs and drop mine.
     - `dispute`: keep theirs and add mine to the note as a dated dispute, for the two writers to settle.

     Then `ctx-promote resolve <hub> <id> <answer>`. It pushes, or stops with status 3 again on the next question. Only the user's own words are an answer: never pick one for them, and never edit the note by hand to get past the question. If they do not answer now, say the commit waits and that `ctx pending` shows the question.
   - Any other failure keeps the commit too. `ctx pending --hub <hub>` says why it waits and what clears it (the host refused the push, the hub could not be reached, the branch kept moving, `HUB.md` holds a publish rule ctx cannot read, a request no longer merges, a checkout of the user's own needs their pull): tell the user both lines. The personal hub has no git step: apply already wrote it.
8. Corrections: for a suspect or wrong entry with evidence from this session, a `dispute` row (target its key; one copy for its hub whose body is the evidence). A replacement is a `supersede` row. Never edit an entry without evidence from this session.
9. Always finish with `ctx-promote cleanup <hub> <checkout>` for each hub you started, also when you stop early or a question from step 7 is still open: it keeps unpushed work and clears the session folder. When you started none, run `ctx place cleanup`: the folder holds every item's raw text, secrets included.

If nothing durable happened, say so and stop; an empty review is a correct result. Never file a secret's value, customer data or anything restricted. The user's own `allow N <reason>` is for text a rule took for a secret by mistake.
