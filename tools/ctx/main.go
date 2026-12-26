package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const version = "0.1.0"

func usage() {
	fmt.Fprintln(os.Stderr, `ctx — context hubs for coding agents
  ctx search "question" [--hub H]... [--repo R] [--label facet=value]... [--kind K] [--path GLOB] [--limit N] [--history] [--json]
  ctx get KEY|ID|PATH [--section H | --full] [--max-tokens N]
  ctx list [--all] [--hub H]... [--repo R] [--label facet=value]... [--kind K]
  ctx related KEY
  ctx sources | ctx howto SOURCE
  ctx route --files a.go b.py ...
  ctx sync [--check | --from DIR] [--hub H]... [--no-views] [--background]
  ctx place signals [items.json] | apply [plan.json] [--dir HUB=DIR]... | session | cleanup
  ctx scan --hub H (--range DIR | FILE...) [--text FILE]... [--plan P] [--manifest M]
  ctx hub list | path NAME | show NAME [--json | --field F] | draft NAME [--accept | --commit DIR] | default NAME|none | remove NAME [--force] | set NAME key=value...
  ctx hub add <git-url|path> [--name N] [--editable] [--path DIR] [--visibility private|team] [--confirm C] [--vectors|--no-vectors] [--format F]
  ctx hub add --query 'CMD {q}' [--get 'CMD {id}'] --map id=FIELD,title=FIELD[,summary=FIELD,path=FIELD] --name N
  ctx report [--today] [--json] [--session current] [--export PATH]
  ctx feedback KEY|source:NAME reused|suspect|wrong|stale|ignored [--note TEXT]
  ctx status [--json] [--cwd DIR]
  ctx config auto-promote on|off | review-model NAME | get auto-promote|review-model
  ctx new [--dir HUB | --local] KIND "title"
  ctx build --hub DIR [--name team] [--format builtin:ctx-agent] --out DIR
  ctx local refresh [--background]
global: --index PATH (before the subcommand)`)
}

// refArg joins positionals back into one entry reference: vault keys hold spaces
// (`ctx get vault:Area 19/My Note.md` works quoted or not).
func refArg(pos []string) string { return strings.Join(pos, " ") }

// splitArgs separates flag tokens from positionals wherever they appear, so `ctx get ID --section Do`
// and `ctx search words --json` both work (Go's flag package stops at the first positional).
// A token that looks like a flag but is not one the command defines stays positional (part of a query).
func splitArgs(fs *flag.FlagSet, args []string) (flags, pos []string) {
	for i := 0; i < len(args); i++ {
		a := args[i]
		if len(a) < 2 || a[0] != '-' {
			pos = append(pos, a)
			continue
		}
		name := strings.TrimLeft(a, "-")
		if eq := strings.Index(name, "="); eq >= 0 {
			name = name[:eq]
		}
		f := fs.Lookup(name)
		if f == nil {
			pos = append(pos, a)
			continue
		}
		flags = append(flags, a)
		isBool := false
		if bv, ok := f.Value.(interface{ IsBoolFlag() bool }); ok && bv.IsBoolFlag() {
			isBool = true
		}
		if !isBool && !strings.Contains(a, "=") && i+1 < len(args) {
			i++
			flags = append(flags, args[i])
		}
	}
	return flags, pos
}

// openFromFlag resolves the index (--index → ./.ctx → ~/.config/ctx/index) and refuses one whose hash
// does not match its manifest.
func openFromFlag(indexFlag string) (db dbHandle, m *Manifest, err error) {
	return openFromFlagWithRetry(indexFlag)
}

// openFromFlagWithRetry retries briefly: another session may be swapping a freshly synced index in.
func openFromFlagWithRetry(indexFlag string) (dbHandle, *Manifest, error) {
	var lastErr error
	for attempt := 0; attempt < 8; attempt++ {
		idx, man, err := locateIndex(indexFlag)
		if err == nil {
			d, m, err := openVerified(idx, man)
			if err == nil {
				return dbHandle{d}, m, nil
			}
			lastErr = err
		} else {
			lastErr = err
		}
		time.Sleep(time.Duration(10*(attempt+1)) * time.Millisecond)
	}
	return dbHandle{}, nil, lastErr
}

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(2)
	}
	args := os.Args[1:]
	indexFlag := ""
	// A leading --index belongs to every subcommand; pull it out so each FlagSet keeps its own flags.
	if len(args) >= 3 && args[0] == "--index" {
		indexFlag, args = args[1], args[2:]
	}
	cmd, args := args[0], args[1:]
	start := time.Now()
	var err error
	switch cmd {
	case "build":
		// CI and tests: index one hub checkout. Machines build their index from every hub with `ctx sync`.
		fs := flag.NewFlagSet("build", flag.ExitOnError)
		dir := fs.String("hub", ".", "")
		name := fs.String("name", "team", "")
		format := fs.String("format", "builtin:ctx-agent", "")
		out := fs.String("out", "build/index", "directory for index.db and manifest.json")
		fs.Parse(args)
		abs, e := filepath.Abs(*dir)
		if e != nil {
			err = e
			break
		}
		h := Hub{Name: *name, Path: abs, Format: *format, Visibility: "team", Mode: "read-only"}
		res := readHub(h)
		m, e := writeIndex(*out, []hubState{{Hub: h, Result: res, Fingerprint: git(abs, "rev-parse", "HEAD"), State: "ok"}})
		if e != nil {
			err = e
			break
		}
		fmt.Printf("index %s: %d notes (%d skipped)\n", m.BuildID, len(res.Notes), len(res.Skipped))
		for _, s := range res.Skipped {
			fmt.Println("  skipped " + s)
		}
	case "search":
		fs := flag.NewFlagSet("search", flag.ExitOnError)
		kind := fs.String("kind", "", "")
		pathGlob := fs.String("path", "", "")
		limit := fs.Int("limit", 10, "")
		history := fs.Bool("history", false, "")
		asJSON := fs.Bool("json", false, "")
		repo := fs.String("repo", "", "")
		var labels labelFlags
		fs.Var(&labels, "label", "")
		var hubsF listFlag
		fs.Var(&hubsF, "hub", "")
		flagArgs, pos := splitArgs(fs, args)
		fs.Parse(flagArgs)
		if *limit > 20 {
			*limit = 20
		}
		query := strings.Join(pos, " ")
		h, m, e := openFromFlag(indexFlag)
		if e != nil {
			err = e
			break
		}
		defer h.Close()
		sc := scope{Repo: *repo, Labels: labels, Hubs: hubsF, TeamOnly: teamOnly()}
		hubsList := resolvedHubs()
		cwd, _ := os.Getwd()
		cards, skippedHubs, e := searchAll(h.DB, hubsList, searchOpts{Query: query, Kind: *kind, PathGlob: *pathGlob, Limit: *limit,
			History: *history, Scope: sc, Prefer: preferHubs(h.DB, hubsList, cwd, repoName())})
		if e != nil {
			err = e
			break
		}
		keys := make([]string, 0, len(cards))
		var out strings.Builder
		for _, c := range cards {
			keys = append(keys, c.Key)
			out.WriteString(renderCard(c) + "\n\n")
		}
		for _, n := range skippedHubs {
			out.WriteString("skipped hub " + n + "\n")
		}
		if *asJSON {
			b, _ := json.MarshalIndent(cards, "", " ")
			out.Reset()
			out.Write(b)
			out.WriteString("\n")
		} else if len(cards) == 0 {
			out.WriteString(noResultsMessage(h.DB))
		} else {
			out.WriteString(otherSourcesFooter(h.DB))
		}
		fmt.Print(out.String())
		logCall(map[string]any{"cmd": "search", "query": query, "k": *limit, "results": keys, "scope": sc.describe(), "tokens_returned": approxTokens(out.String()), "index": m.BuildID, "ms": time.Since(start).Milliseconds()})
	case "get":
		fs := flag.NewFlagSet("get", flag.ExitOnError)
		section := fs.String("section", "", "")
		full := fs.Bool("full", false, "")
		maxTok := fs.Int("max-tokens", 1500, "")
		flagArgs, pos := splitArgs(fs, args)
		fs.Parse(flagArgs)
		if len(pos) == 0 {
			usage()
			os.Exit(2)
		}
		ref := refArg(pos)
		h, m, e := openFromFlag(indexFlag)
		if e != nil {
			err = e
			break
		}
		defer h.Close()
		hubsList := resolvedHubs()
		cwd, _ := os.Getwd()
		pref := copyPreference(preferHubs(h.DB, hubsList, cwd, repoName()), mainTeamHub(hubsList))
		s, e := getCopy(h.DB, ref, *section, *full, *maxTok, teamOnly(), pref)
		if e != nil {
			qs, qe := getFromQueryHub(hubsList, ref, teamOnly())
			if qe != nil {
				err = e
				break
			}
			s = truncate(qs, *maxTok)
		}
		fmt.Println(s)
		logCall(map[string]any{"cmd": "get", "id": ref, "section": *section, "full": *full, "tokens_returned": approxTokens(s), "index": m.BuildID, "ms": time.Since(start).Milliseconds()})
	case "list":
		fs := flag.NewFlagSet("list", flag.ExitOnError)
		all := fs.Bool("all", false, "include deprecated and draft entries")
		repo := fs.String("repo", "", "only entries for this repo (repo:<name> or path:<name>//…)")
		kind := fs.String("kind", "", "only entries of this kind")
		var labels labelFlags
		fs.Var(&labels, "label", "only entries with this label, facet=value (repeatable; all must match)")
		var hubsF listFlag
		fs.Var(&hubsF, "hub", "only these hubs (repeatable)")
		fs.Parse(args)
		h, mf, e := openFromFlag(indexFlag)
		if e != nil {
			err = e
			break
		}
		defer h.Close()
		sc := scope{Repo: *repo, Labels: labels, Kind: *kind, Hubs: hubsF, TeamOnly: teamOnly()}
		text, e := list(h.DB, *all, sc)
		if e != nil {
			err = e
			break
		}
		fmt.Print(text)
		logCall(map[string]any{"cmd": "list", "all": *all, "scope": sc.describe(), "index": mf.BuildID})
	case "related":
		if len(args) == 0 {
			usage()
			os.Exit(2)
		}
		h, _, e := openFromFlag(indexFlag)
		if e != nil {
			err = e
			break
		}
		defer h.Close()
		lines, e := related(h.DB, refArg(args), teamOnly())
		if e != nil {
			err = e
			break
		}
		for _, l := range lines {
			fmt.Println(l)
		}
		logCall(map[string]any{"cmd": "related", "id": refArg(args), "results": len(lines)})
	case "route":
		// `ctx route --files a b`: flag parsing stops at the first non-flag, so strip --files by hand.
		files := args
		if len(files) > 0 && files[0] == "--files" {
			files = files[1:]
		}
		if len(files) == 0 {
			break
		}
		h, m, e := openFromFlag(indexFlag)
		if e != nil {
			err = e
			break
		}
		defer h.Close()
		lines, e := route(h.DB, files, repoName(), scope{TeamOnly: teamOnly()})
		if e != nil {
			err = e
			break
		}
		ids := make([]string, 0, len(lines))
		for _, l := range lines {
			fmt.Println(l)
			if end := strings.Index(l, "]"); strings.HasPrefix(l, "[") && end > 1 {
				ids = append(ids, l[1:end])
			}
		}
		logCall(map[string]any{"cmd": "route", "files": len(files), "results": len(lines), "ids": ids, "index": m.BuildID})
	case "sources":
		h, _, e := openFromFlag(indexFlag)
		if e != nil {
			err = e
			break
		}
		defer h.Close()
		lines, e := sources(h.DB)
		if e != nil {
			err = e
			break
		}
		for _, l := range lines {
			fmt.Println(l)
		}
	case "howto":
		if len(args) != 1 {
			usage()
			os.Exit(2)
		}
		h, _, e := openFromFlag(indexFlag)
		if e != nil {
			err = e
			break
		}
		defer h.Close()
		text, e := howto(h.DB, args[0])
		if e != nil {
			err = e
			break
		}
		fmt.Print(text)
		logCall(map[string]any{"cmd": "howto", "source": args[0]})
	case "new":
		fs := flag.NewFlagSet("new", flag.ExitOnError)
		dir := fs.String("dir", "", "hub checkout to write into (default: current directory)")
		local := fs.Bool("local", false, "write a personal entry (~/.config/ctx/local/entries), never published")
		flagArgs, pos := splitArgs(fs, args)
		fs.Parse(flagArgs)
		if len(pos) != 2 {
			usage()
			os.Exit(2)
		}
		var p string
		var e error
		if *local {
			p, e = newLocalEntry(pos[0], pos[1])
		} else {
			p, e = newEntry(*dir, pos[0], pos[1])
		}
		if e != nil {
			err = e
			break
		}
		fmt.Println(p)
	case "sync":
		fs := flag.NewFlagSet("sync", flag.ExitOnError)
		check := fs.Bool("check", false, "re-read hubs on disk (no network); print the index id")
		var hubsF listFlag
		fs.Var(&hubsF, "hub", "fetch only this hub (repeatable)")
		name := fs.String("name", "", "repo name for the views (default: this repo's directory name)")
		noViews := fs.Bool("no-views", false, "update the index only; do not write INDEX.md or rules into the repo")
		from := fs.String("from", "", "install a prebuilt index (a directory with index.db and manifest.json)")
		background := fs.Bool("background", false, "run detached and return at once (the ctx mod uses this)")
		fs.Parse(args)
		if *background {
			err = runDetached("sync.log", append([]string{"sync"}, withoutFlag(args, "--background")...)...)
			break
		}
		if *check {
			m, e := syncHubs(syncOpts{})
			if e != nil {
				// Say why on stderr; keep serving the installed index when it is still valid.
				fmt.Fprintln(os.Stderr, "ctx sync --check:", e)
				if installed, ve := verify(indexDir()); ve == nil {
					m, e = installed, nil
				}
			}
			if e != nil {
				fmt.Println("index: missing or invalid (run ctx sync)")
			} else {
				fmt.Println("index:", m.BuildID)
			}
			break
		}
		var m *Manifest
		var e error
		if *from != "" {
			m, e = installFrom(*from, indexDir())
		} else {
			m, e = syncHubs(syncOpts{Only: hubsF, Fetch: true, Wait: true})
		}
		if e != nil {
			err = e
			break
		}
		fmt.Printf("index %s: %s\n", m.BuildID, hubSummary())
		if hs, e := loadHubs(); e == nil {
			for _, w := range notFetchedWarnings(hs, previousStates()) {
				fmt.Fprintln(os.Stderr, "ctx:", w)
			}
		}
		if *noViews {
			logCall(map[string]any{"cmd": "sync", "index": m.BuildID, "files": 0})
			break
		}
		db, e := OpenIndex(filepath.Join(indexDir(), "index.db"))
		if e != nil {
			err = e
			break
		}
		defer db.Close()
		n := *name
		if n == "" {
			n = repoName()
		}
		cwd, _ := os.Getwd()
		written, e := writeViews(db, n, cwd)
		if e != nil {
			err = e
			break
		}
		fmt.Printf("wrote %d files for %s\n", len(written), n)
		for _, w := range written {
			fmt.Println("  " + w)
		}
		logCall(map[string]any{"cmd": "sync", "index": m.BuildID, "files": len(written)})
	case "report":
		fs := flag.NewFlagSet("report", flag.ExitOnError)
		today := fs.Bool("today", false, "")
		export := fs.String("export", "", "")
		asJSON := fs.Bool("json", false, "")
		session := fs.String("session", "", "'current' limits the report to this Claude Code session")
		fs.Parse(args)
		sess, e := sessionFilter(*session)
		if e != nil {
			err = e
			break
		}
		lines, e := readLog(*today, sess)
		if e != nil {
			err = e
			break
		}
		if *export != "" {
			err = os.WriteFile(*export, []byte(strings.Join(lines, "\n")+"\n"), 0o644)
			break
		}
		if *asJSON {
			os.Stdout.Write(reportJSON(summarise(lines)))
			break
		}
		printReport(summarise(lines))
	case "feedback":
		fs := flag.NewFlagSet("feedback", flag.ExitOnError)
		note := fs.String("note", "", "")
		flagArgs, pos := splitArgs(fs, args)
		fs.Parse(flagArgs)
		if len(pos) != 2 {
			usage()
			os.Exit(2)
		}
		rec, e := feedbackRecord(pos[0], pos[1], *note)
		if e != nil {
			fmt.Fprintln(os.Stderr, "ctx:", e)
			os.Exit(2)
		}
		logCall(rec)
		fmt.Printf("recorded %s %s\n", pos[1], pos[0])
	case "status":
		fs := flag.NewFlagSet("status", flag.ExitOnError)
		asJSON := fs.Bool("json", false, "")
		cwdFlag := fs.String("cwd", "", "")
		fs.Parse(args)
		cwd := *cwdFlag
		if cwd == "" {
			cwd, _ = os.Getwd()
		}
		h, m, e := openFromFlag(indexFlag)
		if e != nil {
			// The mod reads this; a JSON error object keeps the band informative instead of blank.
			os.Stdout.Write(statusErrorJSON(e.Error()))
			break
		}
		defer h.Close()
		s := status(h.DB, m, time.Now().UTC(), cwd)
		if *asJSON {
			b, _ := json.Marshal(s)
			fmt.Println(string(b))
		} else {
			fmt.Printf("index %s (%d entries, %d days old)\nreview due: %d\nmemory: %s (%d lines)\n", s.BuildID, s.DocCount, s.IndexAgeDays, s.ReviewDue, s.MemoryPath, s.MemoryLines)
			for _, l := range waitingLines(s) {
				fmt.Println(l)
			}
		}
	case "scan":
		code, e := scanCommand(args, indexFlag)
		if e != nil {
			b, _ := json.Marshal(map[string]string{"error": e.Error()})
			fmt.Println(string(b))
			fmt.Fprintln(os.Stderr, "ctx scan:", e)
		}
		os.Exit(code)
	case "place":
		err = placeCommand(args, indexFlag)
	case "hub":
		err = hubCommand(args)
	case "config":
		c := loadConfig()
		switch {
		case len(args) == 2 && args[0] == "get":
			switch args[1] {
			case "auto-promote":
				fmt.Println(map[bool]string{true: "on", false: "off"}[c.AutoPromote])
			case "review-model":
				fmt.Println(c.ReviewModel)
			default:
				err = fmt.Errorf("unknown key %q (auto-promote, review-model)", args[1])
			}
		case len(args) == 2 && args[0] == "auto-promote" && (args[1] == "on" || args[1] == "off"):
			c.AutoPromote = args[1] == "on"
			if err = saveConfig(c); err == nil {
				fmt.Println("auto-promote:", args[1])
			}
		case len(args) == 2 && args[0] == "review-model":
			c.ReviewModel = args[1]
			if err = saveConfig(c); err == nil {
				fmt.Println("review-model:", args[1])
			}
		default:
			fmt.Fprintln(os.Stderr, "usage: ctx config auto-promote on|off | review-model NAME | get auto-promote|review-model")
			os.Exit(2)
		}
	case "local":
		// Older name for `ctx sync --hub personal` (the mod and skills used it before hubs).
		if len(args) >= 1 && args[0] == "refresh" {
			if len(args) == 2 && args[1] == "--background" {
				err = runDetached("refresh.log", "sync", "--hub", "personal", "--no-views")
				break
			}
			m, e := syncHubs(syncOpts{Only: []string{"personal"}, Fetch: true, Wait: true})
			if e != nil {
				err = e
				break
			}
			fmt.Printf("index %s: %s\n", m.BuildID, hubSummary())
			break
		}
		fmt.Fprintln(os.Stderr, "usage: ctx local refresh [--background]")
		os.Exit(2)
	case "version":
		fmt.Println("ctx " + version)
	default:
		usage()
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "ctx:", err)
		os.Exit(1)
	}
}
