# Updating

## A new upstream release

1. Read the release notes and the diff since the pinned commit, for both techo5 and techo5-panel.
2. In `upstream.json`, change the tag and commit. Change `go` too if techo5's CI panel job (`.github/workflows/build.yml`) changed its Go version, and `ndk` if upstream moved.
3. Run `./build.sh`. If a patch no longer applies, rebase it (below).
4. Install over the old one with `pm install -r`. It's the same package and signer, so settings and the Home Assistant pairing stay. Keep the previous APK for rollback.

`build.sh` refuses to build when a tag no longer points at its pinned commit. Review before moving the pin.

Before installing, run the checks in [testing.md](testing.md). Afterwards, check the log lines there too; they need nobody at the Echo.

**Rolling back:** keep the previous `upstream.json` and patch set. Android may refuse to install an older version code over a newer one, so a rollback is a rebuild of the previous set: it gets a newer version code and installs with `pm install -r` like any update. Settings and the Home Assistant pairing stay.

### Example: techo5 v1.6.61 to v1.6.64, techo5-panel v0.1.470628 to v0.1.486563 (December 2026)

The Panel release names the techo5 commit its daemon was built from (`panel-v0.1.486563` = v1.6.64's 13f0d6a5), so the two pins move together. `git rebase --onto <v1.6.64 commit> <v1.6.61 commit> fireos` ran without a conflict, but three places sit next to upstream changes and were checked by hand:

- Patch 0008 makes the exact front end the Panel's default. Upstream's new per-model tag (a model naming its front end in its own file runs there) overrides that per model, as upstream intends.
- Patch 0010's "Alexa, stop" pauses music through upstream's own `PauseAudible`, which already pauses Music Assistant over Sendspin; upstream's new "stop also stops Music Assistant" (#868) is the Direct assistant's tool and the hand Stop.
- Upstream's faster ring hush for a spoken "stop" (#852) sits beside 0010's stop route.

One behaviour change needed a new patch: replies are now fetched from Home Assistant's url (#858), which ours could not reach from the Echo (0012, [architecture.md](architecture.md)). The Panel took our Android 7.1 patches, so only the `ABIS` change is left on that side. Go 1.27.3 and NDK r28c did not change. Then `go test -tags panel ./...` and `build.sh`.

### Example: techo5 v1.6.57 to v1.6.61 (December 2026)

`git rebase --onto <v1.6.61 commit> <v1.6.57 commit> fireos` stopped twice, both times where upstream had added something next to ours:

- `echod/internal/lib/wake/models.go`: upstream's new `Retired` field next to our `Firmware` field. Keep both.
- `echod/internal/feature/voice/conversation.go`: upstream gave `startAudio` an `afterAsk` argument. Our "the request starts where the word ended" block stays, and the call passes `afterAsk`.

After that, `go test -tags panel ./...` passed, as did the Android tests against the firmware's library ([testing.md](testing.md)). The Panel app had no new release; v1.6.61's Panel-side changes were stubs for add-on features the Panel does not run.

## Editing or rebasing a patch

Never edit inside `$WORK/src/*`; every build resets those clones. Use a worktree on a branch:

```sh
W=~/.cache/technolexa
git -C $W/src/techo5 worktree add $W/dev/techo5 -b fireos <pinned commit>
git -C $W/dev/techo5 am $PWD/patches/techo5/*.patch
# edit, test (go test ./... in echod), commit or amend
git -C $W/dev/techo5 format-patch --zero-commit --no-signature -o $PWD/patches/techo5 <pinned commit>..fireos
```

To rebase onto a new tag: `git -C $W/dev/techo5 rebase --onto <new commit> <old commit> fireos`, fix any conflicts, and export again. Do the same for techo5-panel.

Use absolute paths for `-o`: with `git -C`, a relative output path lands inside the clone.

## Other things that drift

- **echo-dot-assist (hassmic) itself.** technolexa uses hassmic for root, its firewall and its boot hook; its voice satellite stays off. That interacts with hassmic's own updates, so update it deliberately and with USB at hand:
  - hassmic's online updater runs inside the satellite, so a technolexa Echo never updates by itself. Updates are pushed (`scripts/ota-push.sh`).
  - A push replaces `device.conf`, so set `KIOSK_PACKAGE` again ([install.md](install.md) step 7).
  - hassmic's `boot.sh` counts the starts of a new build and falls back to the factory copy after 3, unless hassmic's satellite ran for a minute. With the satellite off, check what your build does before relying on an update staying.
  - Builds from 2026-12-02 on stop Amazon's memory guardrail (`perfrecoveryd`) on the Shows. Decide whether you want that ([gotchas.md](gotchas.md)); `hostwatch.sh` logs whether it runs.

  Tested so far: echo-dot-assist build 2026.11.24.013218.

- **hassmic updates** replace `device.conf`, so set `KIOSK_PACKAGE` again ([install.md](install.md) step 7). Check that the `hassmic.conf` hook is still there.
- **Fire OS** stays on the build echo-dot-assist installed. Amazon's updaters are disabled by its lockdown. Newer Fire OS builds may change `libpryon.so`, models or paths: check the backend's log lines after any firmware change.
