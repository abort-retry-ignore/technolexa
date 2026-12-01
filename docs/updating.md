# Updating

## A new upstream release

1. Read the release notes and the diff since the pinned commit, for both techo5 and techo5-panel.
2. In `upstream.json`, change the tag and commit. Change `go` too if techo5's CI panel job (`.github/workflows/build.yml`) changed its Go version, and `ndk` if upstream moved.
3. Run `./build.sh`. If a patch no longer applies, rebase it (below).
4. Install over the old one with `pm install -r`. It's the same package and signer, so settings and the Home Assistant pairing stay. Keep the previous APK for rollback.

`build.sh` refuses to build when a tag no longer points at its pinned commit. Review before moving the pin.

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

- **hassmic updates** replace `device.conf`, so set `KIOSK_PACKAGE` again ([install.md](install.md) step 7). Check that the `hassmic.conf` hook is still there.
- **Fire OS** stays on the build echo-dot-assist installed. Amazon's updaters are disabled by its lockdown. Newer Fire OS builds may change `libpryon.so`, models or paths: check the backend's log lines after any firmware change.
