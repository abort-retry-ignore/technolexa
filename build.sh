#!/bin/sh
# Builds TECHO5 Panel for Fire OS 6 (Echo Show 5 `checkers`, Android 7.1, API 25): upstream techo5 and
# techo5-panel at the tag + commit pairs in upstream.json, with patches/<repo>/*.patch applied on top,
# then upstream's own tools/build-apk.sh. Nothing household-specific is in the patches or this script.
# Part of technolexa: docs/install.md.
#
#   techo5-fireos/build.sh
#
# Environment:
#   WORK       work folder: clones, models, output (default ~/.cache/technolexa)
#   SDK        Android SDK layout: build-tools/<v>, platforms/android-34, ndk/<upstream.json ndk>
#              (default $WORK/sdk)
#   KEYSTORE   signing key, PKCS12 (default ~/.config/technolexa/panel.p12; never in a repository)
#   PASSFILE   its password file (default ~/.config/technolexa/password)
#   ABIS       default "arm64-v8a armeabi-v7a" (upstream's two; check-apk.sh requires both).
#              "arm64-v8a armeabi-v7a x86_64" adds the API-25 emulator.
#
# Output: $WORK/out/techo5-panel-fireos-<version>.apk, .sha256 beside it, and .source (pins, patch
# hashes, Go, NDK). The app's self-updater is built off (PANEL_UPDATE_URL=none): updates come from here.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
work=${WORK:-$HOME/.cache/technolexa}
sdk=${SDK:-$work/sdk}
keystore=${KEYSTORE:-$HOME/.config/technolexa/panel.p12}
passfile=${PASSFILE:-$HOME/.config/technolexa/password}
abis=${ABIS:-"arm64-v8a armeabi-v7a"}

die() { echo "build: $*" >&2; exit 1; }
pin() { python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); v=d[sys.argv[2]]; print(v[sys.argv[3]] if len(sys.argv) > 3 else v)' "$here/upstream.json" "$@"; }

for f in "$keystore" "$passfile"; do
	[ -f "$f" ] || die "no $f"
	case "$(cd "$(dirname "$f")" && pwd)/" in "$here"/*) die "$f is inside the repository" ;; esac
done
ndk_version=$(pin ndk)
[ -d "$sdk/ndk/$ndk_version" ] || die "no NDK $ndk_version in $sdk/ndk"
[ -f "$sdk/platforms/android-34/android.jar" ] || die "no platforms/android-34 in $sdk"

# A clean checkout of the pinned commit, its tag checked against it (a moved tag stops the build),
# then this repository's patches for it.
checkout() {
	name=$1
	repo=$(pin "$name" repository) tag=$(pin "$name" tag) commit=$(pin "$name" commit)
	d=$work/src/$name
	[ -d "$d/.git" ] || git clone -q --filter=blob:none "https://github.com/$repo.git" "$d"
	git -C "$d" fetch -q --force origin "refs/tags/$tag:refs/tags/$tag"
	got=$(git -C "$d" rev-parse "refs/tags/$tag^{commit}")
	[ "$got" = "$commit" ] || die "$repo $tag is $got now, not the pinned $commit: review before moving the pin"
	git -C "$d" checkout -q --detach "$commit"
	git -C "$d" reset -q --hard "$commit"
	git -C "$d" clean -qfdx
	n=0
	for p in "$here/patches/$name"/*.patch; do
		[ -f "$p" ] || continue
		git -C "$d" -c user.name=technolexa -c user.email=build@localhost am -q --keep-cr "$p" ||
			{ git -C "$d" am --abort 2>/dev/null || true; die "patch $(basename "$p") does not apply to $repo $tag"; }
		n=$((n + 1))
	done
	echo "== $repo $tag ($commit) + $n patches"
}
checkout techo5
checkout techo5-panel

# The wake word models the APK carries, by techo5's own pinned URLs and sha256s.
python3 -I "$here/fetch-models.py" "$work/src/techo5/tools/fetch-inputs.py" "$work/models" >/dev/null

mkdir -p "$work/out"
panel=$work/src/techo5-panel
(cd "$panel" && GOTOOLCHAIN=go$(pin go) ANDROID_SDK_ROOT=$sdk ANDROID_PLATFORM=android-34 \
	TECHO5=$work/src/techo5 MODELS=$work/models KEYSTORE=$keystore KEYSTORE_PASS_FILE=$passfile \
	PANEL_UPDATE_URL=none ABIS=$abis sh tools/build-apk.sh) > "$work/out/build.log" 2>&1 ||
	{ tail -30 "$work/out/build.log" >&2; die "upstream build failed: $work/out/build.log"; }

version=$(cat "$panel/build/version-name")
apk=$work/out/techo5-panel-fireos-$version.apk
cp "$panel/build/techo5-panel.apk" "$apk"
(cd "$work/out" && sha256sum "$(basename "$apk")" > "$(basename "$apk").sha256")
{
	echo "version $version"
	echo "abis $abis"
	for n in techo5 techo5-panel; do echo "$n $(pin "$n" tag) $(pin "$n" commit) -> $(git -C "$work/src/$n" rev-parse HEAD)"; done
	for p in "$here"/patches/*/*.patch; do [ -f "$p" ] && echo "patch $(sha256sum "$p" | cut -c1-16) ${p#"$here/"}"; done
	sed -n 's/^go /go /p; s/^ndk /ndk /p' "$panel/build/source"
} > "$apk.source"
echo "== $apk"
cat "$apk.sha256"
