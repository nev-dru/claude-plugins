#!/bin/sh
# Fails if generated content (copies of source code, learner data) is tracked by git.
bad="$(git ls-files | grep -E '(^|/)(lessons|work)/|\.db(-wal|-shm)?$|\.(wav|mp3|ogg)$|(^|/)spans\.jsonl$|(^|/)(feedback|answers)[^/]*\.json$' || true)"
if [ -n "$bad" ]; then
  echo "generated content is tracked by git:"; echo "$bad"; exit 1
fi
