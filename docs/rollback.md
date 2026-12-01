# Rollback

## Back to hassmic's own satellite (minutes, nothing reflashed)

As root on the Echo:

```sh
rm /data/local/technolexa/hassmic-satellite-off
kill "$(cat /data/local/technolexa/hostwatch.pid)"
cmd package set-home-activity --user 0 <previous Home>/<its activity>   # a direct-boot-aware Home
am force-stop app.techo5.panel
start hassmic
```

In Home Assistant, disable or delete the Panel's ESPHome entry. hassmic's own entry comes back when its satellite runs.

To remove technolexa completely:
1. Put back `hassmic.conf.before-technolexa`.
2. Remove `/data/local/technolexa/`.
3. Set `KIOSK_PACKAGE` in `device.conf` back.
4. Make another Home the default, then `pm uninstall app.techo5.panel`.

## Exact rollback (partitions)

Before installing anything, take a raw backup of every partition except `cache` from TWRP, with hashes checked on both ends. To return exactly, write back `system`, `boot` and optionally `userdata` the same way echo-dot-assist writes `system` (piecewise, read back against the image hash).

**Never write `lk`, `preloader` or `tee`.**
