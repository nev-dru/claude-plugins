# @HUB@

Join this hub: in Claude Code, ask Claude to run

```
@JOIN@
```

If you do not have the ctx plugin yet, install it first:

```
/plugin marketplace add nev-dru/claude-plugins
/plugin install ctx@nev-dru
```

Then `ctx search "<words>"` finds this hub's notes in every session, and `/ctx:promote` files what a session learned here after you confirm it. Leave out `--editable` to read only.

- [HUB.md](HUB.md) says what belongs here and where each kind of note goes.
- `check-notes.sh` fails a change that holds a secret, a character nobody can see, or a path of one person's own folder. GitLab runs it from `.gitlab-ci.yml` and GitHub from `.github/workflows/check-notes.yml`, so a note pushed without ctx is checked too. Delete the file of the host you do not use.
- On a change pushed straight to `@BRANCH@` the check runs after the push. It reports the note and does not remove it.
