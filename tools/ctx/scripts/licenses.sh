#!/usr/bin/env bash
# The licences of the modules compiled into the released binaries.
#   list     module, version, licence file and its SHA-256, one per line, tab-separated
#   check    fail unless that list is exactly the one reviewed in licenses.tsv, each under an accepted licence
#   notices  the full text of every licence file, for the release
set -euo pipefail
export LC_ALL=C # one sort order on every computer
cd "$(dirname "$0")/.."

# Licences that allow distribution inside this MIT-licensed program. MPL-2.0 does so for unmodified files
# whose source location is named, which the notices give as module and version.
accepted='MIT|BSD-2-Clause|BSD-3-Clause|0BSD|Apache-2.0|MPL-2.0|Public domain|Patent grant|Attribution link'

modules() {
  local self t
  self="$(go list -m)"
  for t in darwin/arm64 darwin/amd64 linux/amd64; do
    GOOS="${t%/*}" GOARCH="${t#*/}" CGO_ENABLED=0 \
      go list -deps -f '{{with .Module}}{{.Path}}{{"\t"}}{{.Version}}{{"\t"}}{{.Dir}}{{end}}' .
  done | sort -u | awk -F'\t' -v self="$self" '$1 != self'
}

# licence_files <dir>: the licence, notice and patent files at a module's root, by name.
licence_files() {
  local f name
  for f in "$1"/*; do
    [ -f "$f" ] || continue
    name="$(basename "$f")"
    case "$name" in *.go) continue ;; esac
    case "$(printf '%s' "$name" | tr '[:upper:]' '[:lower:]')" in
      licen[cs]e* | copying* | notice* | patents*) printf '%s\n' "$name" ;;
    esac
  done
}

list() {
  local path version dir name found
  modules | while IFS=$'\t' read -r path version dir; do
    found=0
    while IFS= read -r name; do
      found=1
      printf '%s\t%s\t%s\t%s\n' "$path" "$version" "$name" "$(shasum -a 256 "$dir/$name" | awk '{print $1}')"
    done < <(licence_files "$dir")
    [ "$found" = 1 ] || { echo "licenses: no licence file in $path $version" >&2; exit 1; }
  done
}

case "${1:-}" in
  list) list ;;
  check)
    reviewed="$(grep -v '^#' licenses.tsv)"
    current="$(list)"
    if ! diff <(printf '%s\n' "$reviewed" | cut -f1-4) <(printf '%s\n' "$current") >&2; then
      echo "licenses: licenses.tsv does not match the modules compiled in (< reviewed, > compiled in)." >&2
      echo "licenses: read each changed licence, then update its line and licence name in licenses.tsv." >&2
      exit 1
    fi
    if ! printf '%s\n' "$reviewed" | awk -F'\t' -v ok="^(${accepted})([+](${accepted}))*\$" \
      '$5 !~ ok { print "licenses: not an accepted licence: " $0; bad = 1 } END { exit bad }' >&2; then
      exit 1
    fi
    echo "licenses: $(printf '%s\n' "$reviewed" | wc -l | tr -d ' ') licence files match licenses.tsv"
    ;;
  notices)
    echo "Third-party software compiled into ctx"
    echo
    echo "Each module below is used unmodified; its source is the named version of the named Go module."
    echo "The Go standard library and runtime are compiled in under the BSD-3-Clause licence and patent"
    echo "grant printed below for golang.org/x/sys (Copyright 2009 The Go Authors)."
    modules | while IFS=$'\t' read -r path version dir; do
      while IFS= read -r name; do
        printf '\n================================================================================\n'
        printf '%s %s: %s\n' "$path" "$version" "$name"
        printf '================================================================================\n\n'
        cat "$dir/$name"
      done < <(licence_files "$dir")
    done
    ;;
  *)
    echo "usage: scripts/licenses.sh list|check|notices" >&2
    exit 2
    ;;
esac
