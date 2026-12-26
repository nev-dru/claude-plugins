#!/usr/bin/env bash
# Publish this source's binaries as the release scripts/tag.sh names: ctx-<first 12 hex of this folder's
# git tree id>.
# Needs gh with GH_TOKEN (CI) or a signed-in gh, and GH_REPO or an origin remote to name the repository.
set -euo pipefail
cd "$(dirname "$0")/.."

tag="$(scripts/tag.sh)"
assets=(ctx-darwin-arm64 ctx-darwin-amd64 ctx-linux-amd64 SHA256SUMS THIRD_PARTY_LICENSES.txt)

# The answer's first line says whether the release is a draft; the rest are the names of its files.
exists=0
answer=""
if answer="$(gh release view "$tag" --json isDraft,assets --jq '(if .isDraft then "draft" else "published" end), .assets[].name' 2>/dev/null)"; then
  exists=1
fi
if [ "$exists" = 1 ] && [ "$(head -n 1 <<< "$answer")" = draft ]; then
  # gh uploads into a draft and publishes it last, so a draft is what a stopped run leaves behind. Nothing
  # publishes it later, and its files may be cut short. It was never public, so no one pinned a checksum
  # from it: remove it and publish all the files again.
  gh release delete "$tag" --yes
  exists=0
  answer=""
fi
have="$(tail -n +2 <<< "$answer")"
missing=()
for a in "${assets[@]}"; do
  grep -qxF "$a" <<< "$have" || missing+=("$a")
done
if [ "$exists" = 1 ] && [ "${#missing[@]}" = 0 ]; then
  echo "release $tag already holds this source; nothing to publish"
  exit 0
fi

make dist
scripts/licenses.sh notices > dist/THIRD_PARTY_LICENSES.txt
(cd dist && shasum -a 256 -c SHA256SUMS)

if [ "$exists" = 1 ]; then
  # A published release that lost a file gets it back. Published files are never replaced: a checksum
  # someone already pinned must keep matching.
  files=()
  for a in "${missing[@]}"; do files+=("dist/$a"); done
  gh release upload "$tag" "${files[@]}"
  echo "release $tag completed with: ${missing[*]}"
  exit 0
fi

files=()
for a in "${assets[@]}"; do files+=("dist/$a"); done
gh release create "$tag" "${files[@]}" \
  --target "$(git rev-parse HEAD)" \
  --title "ctx ${tag#ctx-}" \
  --notes "ctx built from tools/ctx at $(git rev-parse --short HEAD) for darwin-arm64, darwin-amd64 and linux-amd64. Check a download with: shasum -a 256 -c SHA256SUMS --ignore-missing" \
  --latest
echo "published $tag"
