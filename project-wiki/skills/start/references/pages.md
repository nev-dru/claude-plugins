# How to write a page

One subject for each page, in the folder that fits it. Properties stay flat: no lists inside lists. ctx and Obsidian read them, and neither is needed.

| Folder | One page for | File name | `status` |
|---|---|---|---|
| `requirements/` | one thing that must be true or be built | `holding-time.md` | draft, active, disputed, superseded |
| `owners/` | one team or system: what it runs, and what shows that | `code-service.md` | draft, active |
| `questions/` | one gap, contradiction or blocker, and who can answer it | `2026-03-06-two-people-one-code.md` | open, answered |
| `decisions/` | one decision: what, who, when, and the question it settles | `2026-03-06-codes-work-offline.md` | active, superseded |

`glossary.md` holds words that mean something of their own here, or that two teams use differently.

```markdown
---
title: How long an item stays in the locker
date: 2026-03-06
status: active
ids: [REQ-1, LOCK-SYS-101]
---
# How long an item stays in the locker

REQ-1 sets 72 hours: "The library keeps an item in the locker for 72 hours." [[prd#p9]]
Its status in the requirements list is Approved [[requirements#p4]].
Our service has no such limit yet: `src/holds.py:41`.
Settled by [[2026-03-06-items-stay-three-days]].
```

- **Point at what it rests on.** Each statement carries its piece, `[[prd#p9]]`, or its line of code, `` `src/holds.py:41` ``. Without either, write `assumed: true` in the properties, and say in the text who could confirm it.
- **Quotation marks are only for words copied from a piece**, with the pointer in the same paragraph or list item. The check looks them up. Leave out words with `…`. Quote each piece on its own. Put names of things in code marks, not in quotation marks.
- **Keep the documents' own IDs and statuses.** The IDs go into `ids`. Say so when two documents give one thing different IDs or statuses.
- **A page's file name is its ID.** Do not rename a page. Links go by the name alone, so a name is used once in the wiki.
- **Link pages both ways.** A decision names the question it settles and the requirements it changes, and each of those names the decision. `project-wiki show "<project>" prd#p9` lists the pages that rest on a piece.
- **`~~crossed out~~`** in a piece means the document struck those words. They no longer hold.
- **`hidden: yes`** on a piece means the document does not show it. Say so when you rest a page on it.
- **Two documents disagree**: do not choose. Write a page under `questions/` that points at both.
- `[[prd#p9]]` always means the current version. `[[prd-v1#p9]]` means version 1 and stays so.
