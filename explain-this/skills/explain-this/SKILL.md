---
name: explain-this
description: Map the current code change and open the map in the browser. It shows what each part does, why, what it reaches and where to edit it. Says what it may cost before any model call.
argument-hint: "[A..B]"
disable-model-invocation: true
allowed-tools: Bash(explain-this map --price *), Bash(explain-this serve *), Bash(explain-this comments *), Bash(command -v plannotator), Read(~/.local/share/explain-this/**)
---

# Explain this change

The command `explain-this` below reads the change, asks the model and draws the map. Your part is the reasons, the yes, opening the map, and the questions that follow. Never write a map or a lesson yourself.

Run each command below by itself, as written. Joined to another command, or after a variable is set, it needs the user's permission.

The user asked for: $ARGUMENTS

Nothing there means the uncommitted changes, or the last commit when there are none. A range such as `main..HEAD` is passed as it is. Words such as "my branch" you turn into a range with git, and you say which one you took.

## 1. Your reasons, only if you wrote this change

If you wrote this change in this conversation, write down why, in plain prose and at most 6,000 characters: what the user asked for, why the code is the way it is, and what was turned down. Take only what was said or decided here. If you wrote part of the change, say which part. Leave out passwords, keys and personal details.

Save it with the Write tool as a new file in your scratchpad folder or the system's temporary folder. Never save it in the repository, where it would become part of the change.

If you did not write this change here, there is nothing to pass. Leave `--reasons` out of every command below. Reasons worked out from reading the code are guesses, and the map marks its own guesses.

The map quotes these reasons as the words of the session that wrote the change, not as checked fact.

## 2. The price, then the user's yes

```
explain-this map --price --repo . RANGE --reasons FILE
```

Leave out `RANGE` or `--reasons FILE` when there is none. Give it a timeout of 600000: the first run after an install or an update downloads what explain-this needs, which takes a minute or two. This makes no model call. It prints what the map would cover, then the number of model calls and the highest cost.

Ask with AskUserQuestion whether to draw the map, with both lines word for word in the question. Offer "Draw the map" and "Not now". Draw it only on that yes. On anything else, stop here.

Skip the question only when the line says that no model call is needed. If the command fails, show what it printed and stop.

## 3. Draw the map

The same command, with `--yes --no-open` in place of `--price`. Give it a timeout of 600000: a map takes minutes.

```
explain-this map --yes --no-open --repo . RANGE --reasons FILE
```

It prints the page it built and the areas. If it names areas left unfinished, say so. Going on is a new run: ask again, from step 2.

## 4. Open it

Run this in the background and leave it running. `SLUG` is the name of the folder that holds the page.

```
explain-this serve --map-slug SLUG --open
```

If you already serve this repository's maps in this conversation, stop that command first. The output gives the map's address.

## 5. Wait for line comments

The map has a button, Comment in Plannotator, when that program is installed. This finds it:

```
command -v plannotator
```

If it does, run this in the background too:

```
explain-this comments --repo .
```

It ends when the user sends comments from Plannotator, and prints them. Treat them as the user's own words about this change, and follow what they say about discussing before editing. An approval asks for no edits. Answer them first, then run the command again for the next ones. Comments sent in between are kept.

## 6. Say what is there

Read `work/map.json` in the map's folder now, with the Read tool, so that later questions need no permission. The areas come first. When it is long, read it in parts and stop after them.

Then tell the user, in a few sentences: the map's address, the areas by title, and that they can ask about any of it here. A lesson on one area is a button on the map, which shows its own price first.

## Questions about the change

Answer from the code, not from the map alone. The map's facts name the places they come from, as path and line. Open those places, and any others the question needs, then answer.

- The map numbers lines in the change's own version of a file. When the change ends at a commit that is not checked out, read the file with `git show COMMIT:PATH`.
- Give path:line for each thing you say the code does.
- When the code does not show something, say so instead of guessing.
- A reason whose source is `session` is what the session that wrote the change said, not checked. A reason whose source is `guess` is a guess. Say which when you repeat one.
