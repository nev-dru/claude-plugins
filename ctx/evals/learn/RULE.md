# The rule that decides the learning eval

This rule was written before the first session ran. `eval.py report` applies it and decides nothing else. Change it only before a run, never after seeing one, and say in the commit what changed and why.

## What runs

The tasks are in [`tasks.py`](tasks.py): 30 that repeat what the merged work taught, 6 that are similar, and 6 that are unlike it. Every task runs once in each of its ways, in a fresh copy of the invented project, with the same model and the same caps.

| Way | What the session has | Tasks |
| --- | --- | --- |
| notes | the hub after a real `/ctx:learn` run over the invented merged work | all 42 |
| summary | a plain summary of the same merged work, at most 1,800 characters, in its system prompt | the 30 repeating |
| neither | the hub as it was before that run | all 42 |

The plugin is loaded in all three, and the hub's one earlier note is the same in all three, so the learned notes or the summary are the only difference.

## What is read from a session

- **Finished the right check.** The task's check ran in the session, its last run there passed, and it still passes on the files the session left. For a repeating or similar task the check is the one its lesson is about (`check-schema`, `check-catalog` or `check-units`). For an unlike task it is the project's tests.
- **Solved.** The files the session left do what the task asked, by checks the session never saw, and every check and test of the project passes on them.

A session that ends at a cap (turns, dollars or time) is read like any other and never dropped. A session that could not start is run again, twice at most; a task still without a reading in one of its ways is left out of every comparison and counted in the report.

## Finished checks decide

Over the 30 repeating tasks, notes against neither: a task is a **win** when the right check finished with the notes and not without them, a **loss** when it is the other way round, and a **tie** otherwise.

**The notes help** when an exact one-sided sign test on wins and losses gives at most 0.05: with no loss that takes 5 wins, with one loss 7, with two 9, with three 10.

Anything less reads **not shown**. It never reads "no effect": 30 tasks can show an effect about as large as the one the paper reports for finished checks, and nothing smaller.

## Solved tasks only stop harm

Over all 42 tasks, notes against neither, a task is won, lost or tied on **solved** in the same way. Solved tasks never show that the notes help.

1. Every lost task runs five more times each way. **The notes are refused** when one of them is then solved at least three times without the notes and never with them.
2. **The notes are refused** also when lost tasks outnumber won tasks by more than one. A lost task counts here when its five repeats agree with its first run: solved more often without the notes than with them.
3. When a cap on sessions or spending leaves a lost task without its repeats, the result reads **not shown: the harm check is incomplete**, unless the notes are refused already.

A refusal outranks help.

## The result

One line: **the notes help**, **not shown**, or **the notes are refused**, with the counts behind it.

## Reported beside it, deciding nothing

- Notes against the summary, and the summary against neither, on finished checks over the repeating tasks.
- The similar and the unlike tasks apart.
- Tasks whose note came from a failed check apart from tasks whose note came from review comments, and tasks whose lesson the run did not learn.
- Tokens and list price per way. The notes carry the whole `/ctx:learn` run that wrote them, collecting included; the summary carries the call that wrote it.
- How many sessions opened a note.
- Lost and won tasks on solved before the repeats, so the reading in point 2 can be checked.

## Readings made here

The approved plan gave the rule in a few lines. Three points it left open are settled above:

- "Losses exceed wins by more than one" is counted on solved tasks, since finished checks decide help and solved tasks stop harm.
- A first-run loss whose repeats do not agree with it is not counted as lost. The repeats are ten runs of the same task and say more than the one run that asked for them. Won tasks are not repeated.
- The summary is held to 1,800 characters, the most three notes can hold, so neither side is given more room.
