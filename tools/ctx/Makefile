# ctx is the program the ctx plugin runs (../../ctx).
#   check           go vet, go test and the release and pin scripts' tests
#   build           build/ctx for this computer
#   dist            the three released platforms and SHA256SUMS, in a new dist/
#   pin             build dist/ and name this committed source's build in the plugin (../../ctx/bin/ctx.pin)
#   pin-check       the plugin's pin names this committed source and the checksums in dist/
#   licenses-check  every licence file compiled into the binaries is the one reviewed in licenses.tsv

PLATFORMS := darwin-arm64 darwin-amd64 linux-amd64

.PHONY: check build dist pin pin-check licenses-check

check:
	go vet ./...
	go test ./...
	scripts/test_release.sh
	scripts/test_pin.sh

build:
	go build -o build/ctx .

# -trimpath and -buildvcs=false keep the folder and the commit of the build out of the binaries, so the
# same source built with the Go version go.mod names gives the same checksums on any computer.
# dist/ must not exist yet: a binary left from an earlier build would enter SHA256SUMS.
dist:
	mkdir dist
	for t in $(PLATFORMS); do \
	  GOOS=$${t%-*} GOARCH=$${t#*-} CGO_ENABLED=0 go build -trimpath -buildvcs=false -ldflags "-s -w" -o dist/ctx-$$t . || exit 1; \
	done
	cd dist && shasum -a 256 ctx-* > SHA256SUMS

pin:
	scripts/pin.sh write

pin-check:
	scripts/pin.sh check

licenses-check:
	scripts/licenses.sh check
