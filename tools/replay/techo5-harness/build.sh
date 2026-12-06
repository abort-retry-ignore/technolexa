#!/bin/sh
# Build TECHO5's own microphone path (zz_wavreplay_test.go, package mic) and its microWakeWord detector
# (zz_wavscore_test.go, package detect) as test binaries for this PC, from an upstream TECHO5 tag. Not upstream code;
# nothing here goes into TECHO5.
#
#   TECHO5_SRC=<a techo5 clone> OUT=<folder> tools/replay/techo5-harness/build.sh [TAG]
#
# TAG defaults to the one upstream.json pins. TECHO5_SRC defaults to build.sh's clone ($WORK/src/techo5, WORK
# default ~/.cache/technolexa); OUT to tools/replay/build. Makes t5-mic-cronos.test (2-mic Shows), t5-mic-dot.test
# (TECHO5 Dot's 9-channel capture) and t5-detect.test. Needs Go; GOTOOLCHAIN defaults to upstream.json's pin.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
TAG=${1:-$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["techo5"]["tag"])' "$ROOT/upstream.json")}
SRC=${TECHO5_SRC:-${WORK:-$HOME/.cache/technolexa}/src/techo5}
OUT=${OUT:-$HERE/../build}
[ -d "$SRC/.git" ] || git clone -q https://github.com/HuskerMinion/techo5.git "$SRC"
WT=$(mktemp -d)
git -C "$SRC" fetch -q --force origin "refs/tags/$TAG:refs/tags/$TAG"
git -C "$SRC" worktree add -q --detach "$WT/t" "$TAG"
trap 'git -C "$SRC" worktree remove --force "$WT/t"; rmdir "$WT"' EXIT
cp "$HERE/zz_wavreplay_test.go" "$WT/t/echod/internal/hardware/mic/"
cp "$HERE/zz_wavscore_test.go" "$WT/t/echod/internal/feature/detect/"
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
cd "$WT/t/echod"
export GOTOOLCHAIN=${GOTOOLCHAIN:-go$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["go"])' "$ROOT/upstream.json")}
go test -c -o "$OUT/t5-mic-cronos.test" ./internal/hardware/mic/
go test -c -tags dot -o "$OUT/t5-mic-dot.test" ./internal/hardware/mic/
go test -c -o "$OUT/t5-detect.test" ./internal/feature/detect/
echo "built $TAG harnesses in $OUT"
