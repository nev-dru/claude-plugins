---
hub: "@HUB@"
format: 1
audience: human
description: # one line that says what this hub is about; ctx shows it to every agent that can read the hub
# A note is a file of its own in the folder of its kind, so two people who add one at the same time never edit the
# same file. ctx refuses a note that lacks a required field. Add a kind by adding a line.
notes:
  decision: { folder: decisions, file: "{date}-{slug}.md", require: [title, date] }
  note: { folder: notes, file: "{slug}.md", require: [title] }
links: wikilink
# push: a confirmed note goes straight to the branch. request: it waits in a merge or pull request for a review.
publish: @PUBLISH@
exclude: [README.md]
---
# @HUB@

## What belongs here

Fill this in: one line for each kind of thing the team files here, and one for what stays out. An agent that picks a hub for a note reads this section.

## Filing rules

- One fact or decision per note, with a title that states it.
- Change the note that is already there instead of adding a second one about the same thing.
- No passwords, keys or tokens, and no paths of one person's own folder. The check on every change fails on them.
