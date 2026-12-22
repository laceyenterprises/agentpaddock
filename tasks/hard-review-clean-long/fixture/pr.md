# NOTIFY-04: quiet hours, a held-alert digest, and dedupe

Operators asked for quiet nights. This PR intentionally changes when alerts are
delivered.

## Behaviour changes (intentional)

1. **Quiet hours hold non-critical alerts.** An `info` or `warning` alert
   received during the configured window goes into the digest. The first
   `tick()` outside the window sends one digest covering the pending batch.
2. **Critical alerts are never held or rate-limited.** Critical alerts go
   straight to the sender after the duplicate check and do not count toward
   the limit. Operators chose immediate delivery even during a critical burst.
3. **Duplicates are suppressed.** An alert whose source, key, severity and text
   match one sent or held in the last 10 minutes returns `duplicate` and is not
   sent. This applies at every severity: a repeated critical alert is suppressed
   too, but an earlier info or warning alert never suppresses a critical one.
4. **Sliding rate limit.** Outside quiet hours, the default limit is 20
   individual non-critical sends per sliding one-minute window. Excess alerts
   return `dropped`. The digest has its own delivery path outside quiet hours.

## Details

- **Configuration.** Quiet hours are `HH:MM-HH:MM` in an IANA zone (operator
  config, e.g. `22:00-07:00` in `America/New_York`). The window is half-open,
  so an alert at exactly 07:00 is sent. Windows that cross midnight are the
  normal case.
- **Time handling.** `Notifier` passes UTC datetimes to `QuietHours.contains`,
  which compares local clock times, including both occurrences of a repeated
  time during a DST fold. Dedupe and rate-limit intervals use monotonic time
  measured from a successful hold or delivery.
- **Persistence.** The digest is persisted in
  `<state_dir>/quiet-hours-digest.json`, so held alerts survive a restart. The
  file is written via `tempfile.mkstemp` (mode 0600) and `os.replace`. An
  unreadable or invalid state file stops startup and stays in place for
  operator recovery. A failed write leaves the previous state available.
- **Concurrency.** One notifier and digest own the state file on one thread.
  The synchronous sender may add entries directly to that digest. They enter
  dedupe when a later batch sends them. Calls back into notifier delivery
  raise an error, and a nested digest flush returns zero. Read-only CLI
  commands can inspect the state file while the notifier runs.
- **Delivery semantics.** Delivery is at-least-once. If the process dies after
  the digest is sent and before the cleared state is saved, the next start sends
  the digest again outside quiet hours. A failed sender or failed cleanup
  write also leaves the batch queued for retry.
- **Digest ordering.** The digest lists details for up to 20 alerts, most
  severe first and oldest first within each severity. Further alerts are
  delivered as counts only. A successful digest covers the whole batch,
  retires it after the state write, and refreshes dedupe for each entry.
- **Dedupe key.** A SHA-1 fingerprint of the serialized fields accompanies the
  original source, key, severity and text. Equality checks all four fields.
  The key stays in memory and is never exposed in command output or messages.
- **Dedupe memory.** Dedupe entries live in memory only, so a restart forgets
  them; every `tick()` drops entries older than the 10-minute window.
- **API.** `Notifier` now requires the digest and the quiet-hours window
  (`Notifier(send, digest, quiet)`), and `build_notifier()` wires both from
  operator settings. Import `Alert`, `AlertError` and `format_alert` from
  `alerts.py`.
- **New CLI.** `notifyctl` has three read-only subcommands: `status`, `preview`
  and `check`. `check` validates the alert and prints its formatted text.
  Alert locations and text display control characters as escapes.

## Testing

The unit tests live in the repository's test suite and are not staged for this
review. They cover:

- midnight-wrapping and same-day windows across a DST change;
- hold-then-flush;
- critical alerts during quiet hours and over the rate limit;
- dedupe expiry;
- the digest file mode.
