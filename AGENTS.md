# Instructions for AI agents

You are helping someone run TECHO5 on an Echo's own Fire OS with Amazon's microphone processing and wake word. The person owns the device. Work carefully: a wrong partition write can brick it, and a leaked token can open their Home Assistant.

## Read first

1. [docs/architecture.md](docs/architecture.md): what each layer owns and why.
2. [docs/install.md](docs/install.md): the runbook, in order.
3. [docs/gotchas.md](docs/gotchas.md): everything that went wrong once. Don't repeat it.
4. [docs/comparison.md](docs/comparison.md) if the person is choosing between technolexa and TECHO5 Linux with Amazon's pieces.
5. [docs/testing.md](docs/testing.md) before installing a change on an Echo, above all one nobody can reach in person.

## Hard rules

- **Never write the `lk`, `preloader` or `tee` partitions**, from TWRP, fastboot or anything else. Before flashing anything, take a raw backup of every partition except `cache` and compare hashes on both ends.
- **Never put private material in this repository or in an issue:** Amazon's files (firmware, `/system` libraries, models, calibration data such as `/proc/idme/miccal*`), signing keys, Home Assistant tokens, Wi-Fi details, addresses, serial numbers, names, recordings of people.
- **Never give the Echo a Home Assistant admin token.** TECHO5's own HA access (weather, cameras, glance chips) takes a token from a dedicated non-admin user.
- **One recorder.** Fire OS hands Amazon's processed microphone stream (`VOICE_RECOGNITION`) to a single recorder. Stop hassmic's satellite (`stop hassmic`) before expecting TECHO5 to hear anything; keep hassmic's firewall service (`hassmic_fw`) running.
- **Keep the APK signing key** (outside every repository). A different signer cannot update the installed app in place; that would mean uninstalling it and losing its settings and HA pairing.
- **Don't edit patches inside `$WORK/src/*`.** Every `build.sh` run resets those clones. Use a git worktree (see [docs/updating.md](docs/updating.md)).
- **Never `pkill -f <name>` over a remote shell.** It matches the shell running your command and kills it. Use pid files or `pkill -x`.
- **Don't probe Home Assistant's `/api/` without a token.** The 401 is logged as a failed login, and HA can ban the address. Use `GET /manifest.json` to test reachability.
- **Ask before anything outward-facing** (upstream issues or PRs, publishing builds) and before anything hard to undo on the device.

## Device facts (Echo Show 5 1st gen, `checkers`, Fire OS 6574.1 build 8149, Android 7.1.2, API 25, 32-bit ARM userland)

| Thing | Where |
|---|---|
| Amazon wake word engine | `/system/lib/libpryon.so` (needs libfst, libfstfar, libc++_shared from `/system/lib`) |
| Wake word models | `/system/local/models/keyword/<locale>/{ALEXA,AMAZON,COMPUTER,ECHO}` |
| Amazon microphone processing | `/system/lib/libasp.so`, run inside `audioserver` by the audio HAL (`audio.primary.mt8163.so`); data in `/system/vendor/etc/audio-algorithms/`; its binder service `audiosignalprocessor` (listening mode: command 146) |
| hassmic | `/data/local/hassmic/` (installed copy in `ota/current/`, settings `hassmic.conf`, model list `device.conf`), fallback `/system/hassmic/`; init services `hassmic` (satellite) and `hassmic_fw` (firewall) |
| Word aligner models (from hassmic) | `/system/hassmic/alexa-en-US.wa`, `/system/hassmic/english_mfa.was` |
| TECHO5 Panel | package `app.techo5.panel`, state `/data/data/app.techo5.panel/files/`, log in logcat tags `techo5`, `techo5-panel` (no log file) |
| technolexa host duties | `/data/local/technolexa/` (`hostwatch.sh`, `hostwatch.conf`, `hostwatch.log`, `hostwatch.pid`, flag `hassmic-satellite-off`) |

Fire OS has toybox, `am`, `pm`, `cmd`, `settings`, `svc`, `logcat`, `input`, `screencap`; no `stty`. Its toybox `date` ignores `-u` when parsing: use `TZ=UTC`.

## Checks

```sh
adb shell 'pidof audioserver; ps -A | grep -E "techo5|libechod"'           # Amazon's audio service and TECHO5's daemon
adb shell 'logcat -d -s techo5 | grep -E "wake word (loaded|ready)|engine=pryon" | tail'
adb shell 'logcat -d -s techo5 | grep "Amazon.s engine" | tail'            # accepts, near misses, alignment, what plays
adb shell 'logcat -d -s techo5 | grep "listening mode" | tail'             # on at each turn, off after (0006)
adb shell 'getprop init.svc.hassmic; getprop init.svc.hassmic_fw'          # stopped / running
adb shell 'tail -20 /data/local/technolexa/hostwatch.log'
```

In Home Assistant, the device's wake word select should read **"Alexa (Amazon)"**, and the device log should say `engine=pryon`.

## Keep the docs current

When you learn something about a device, model or firmware build, add it to the matching doc with its date. Put failures in [docs/gotchas.md](docs/gotchas.md) so they aren't retried. Correct or delete any claim that turns out to be wrong.
