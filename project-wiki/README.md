# project-wiki

A Claude Code plugin that keeps one wiki folder for each project, and starts or resumes the work in it.

Requirements arrive as Word files, Confluence pages, Jira and Jama exports, PDFs, spreadsheets, pictures and mails. This plugin saves each one unchanged and turns its text into numbered pieces that stay the same between sessions. The pages you and Claude write point at those pieces, so every statement can be looked up. When a newer version of a document arrives, you see which pieces changed and which of your pages rest on them.

## Install

```
/plugin marketplace add nev-dru/claude-plugins
/plugin install project-wiki@nev-dru
```

Claude Code asks for the **wiki folder** when you enable the plugin: the folder that will hold one folder for each project. Choose a place outside every git repository. The program refuses one inside. To change it later: `/plugin configure project-wiki@nev-dru`.

You need macOS or Linux with Python 3.9 or later, and Python 3.11 or later to read PDFs. The plugin installs nothing else.

## Before you save real documents

- Check what your company lets you give an AI tool. What Claude reads from the wiki goes to the model you use, like any file it reads.
- The program itself sends nothing over the network and follows no link in a document.
- If the wiki folder syncs to a cloud service, the documents go there too. The program warns when the folder's path shows that.

## Use it

Say what you have, in your own words:

> New project: the pickup lockers. Everything the branches sent me is in ~/Downloads/lockers. Our service is the repository ~/code/locker-service.

> I'm back on the pickup lockers. Where do we stand?

> They sent me a new PRD, ~/Downloads/lockers-prd-final.docx. What does that change for us?

Or start it with `/project-wiki:start`. When two projects fit what you said, it asks which one before it writes anything.

## What is in a project's folder

```
pickup-lockers/
  HUB.md         what this project is and how its pages are filed
  STATUS.md      where the work stands and the next step; a new session reads it first
  timeline.md    the log: what was saved, decided and changed
  sources/       one page for each saved file, in a folder for where it came from
    confluence/
      2026-03-02-prd-v1.md      version, date, what was read, what could not be converted
      original/prd-v1-original.docx      the file as it came
  pieces/        the documents' text in numbered pieces
    prd.md       always the current version
    earlier/     the versions before it
    pictures/
  requirements/  owners/  questions/  decisions/     the pages you and Claude write
  glossary.md
  our-team.md    what your own code does today, drafted from it for you to correct
notes/code.md    beside the projects: the code tools this computer has, and how to use them
```

A page points at a piece as `[[prd#p9]]`. The numbers stay when a newer version arrives, and the number of a removed piece is never used again.

## What it can read

| File | What becomes a piece | What it cannot do |
|---|---|---|
| Word (`.docx`) | paragraph, heading, list item, table row, picture | page headers and footers, deleted passages, charts and SmartArt are named and not converted |
| Confluence Word export (`.doc`), HTML, `.mht` | the same | a picture that is not beside the file is named; so are buttons, choices and filled-in fields |
| Mail (`.eml`) | the same, with who wrote it and when | files that came with it are named; save and add each one |
| Excel (`.xlsx`) | row, with its column names; text box; also hidden sheets, marked | charts and page headers are named; formulas show their last saved value |
| CSV, such as Jira's | row, with its column names | |
| PDF | paragraph, heading, picture, row of a table | scanned pages and drawings have no text; the page numbers are listed so that Claude looks at them. So are pages with comments, crossed-out marks or filled-in fields |
| Markdown, text | paragraph, heading, list item, table row | |
| Picture | the picture | words that Claude reads from one are saved as pieces marked `from_picture` |

- A requirement's own ID and status go with its piece, when the file has a column or field for them. `--id-column` and `--status-column` name a column that was not recognised.
- An old `.xls` or `.doc`, a file with a password, and any other format are saved and named as not converted. Export them again as `.xlsx`, `.docx` or PDF.
- Struck-out words stand between `~~` marks. Where a file crosses out in a way the program cannot follow, such as an Excel rule about a cell's value, it says so. A style sheet beside an HTML page is not read. Comments and hidden text are pieces of their own, marked as such.
- The addresses behind links are counted and not copied. The saved file has them.
- `add` prints the date it took for each file and where from. A wrong date, title, address or version name is corrected by adding the same file again with `--date`, `--title`, `--url` or `--their-version`. The pieces and the links to them stay. When a document went back to an earlier text, add that file with `--replaces prd`: it becomes a newer version, with its changes listed and the pages marked.
- Add a file again after you installed a newer Python, put a missing picture beside it, or want to name its ID column: it is converted anew under the same version, and its pieces keep their numbers. When that would change the words of a saved piece, the saved pieces stay, and the program says which ones and what you can do.

Each saved file's page has a list "Not converted". The program lists what it notices; look at the document itself before you rest something important on a piece.

## Connectors

Exported files are enough. If you have set up the official Atlassian, Jama or Figma connector in Claude Code, the skill can read through it when you ask, and saves what it read as a file first. It never writes through one.

## ctx and Obsidian

Neither is needed.

- **[ctx](../ctx)** can search the wiki beside your other notes: `ctx hub add <wiki folder>/pickup-lockers`.
- **Obsidian** can open a project's folder as a vault. Links, properties and embedded pictures are in the form it reads.

## The program

The skill runs it for you. It also works by hand from the plugin's folder: `bin/project-wiki --help`.

| Command | What it does |
|---|---|
| `list`, `new` | the projects in the wiki folder; start one |
| `add` | save files and cut them into pieces; `--replaces prd` for a newer version; the same file again to correct its date or title |
| `pieces`, `show` | read a document's pieces; read single pieces, the pages that point at them, and two versions side by side |
| `read`, `picture-text` | note what was read; save the words of a picture |
| `check` | every pointer names a real piece, every quote stands in its piece, and no source was changed |
| `checked` | take the "check again" mark off a page |
| `log` | one line in the timeline |

## Work on the plugin

```
cd tests && python3 -B -m unittest       # the program; the PDF tests need Python 3.11
tests/test_ctx.sh                        # the real ctx reads a wiki; needs Go, or CTX_BIN=<a built ctx>
python3 tests/live/sessions.py <new folder>      # five real Claude Code sessions on your own sign-in
```

Run the live sessions after a change to the skill. The invented documents and how to make them are in [`tests/files/`](tests/files). Use only invented examples here: the repository is public.
