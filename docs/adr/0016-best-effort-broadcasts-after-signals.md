# ADR-0016: Live broadcasts are best-effort and go after the signals

- **Status:** Accepted
- **Date:** 2026-12-18
- **Builds on:** ADR-0003 (ids, not HTML, over the channel layer)

## Context

`ChatService` registered one `transaction.on_commit` callback per write. For a
post it broadcast the `created` event and the sidebar updates first, and only
then sent `message_posted`, `user_mentioned`, `reference_added` and
`thread_replied`. `Broadcaster._send` called the channel layer's `group_send`
with no error handling, and the callback was not robust.

So when the channel layer was unreachable (Redis restarting, a network blip)
while someone posted, the message was saved but:

- the exception escaped the on-commit hook, and the person got a 500 for a
  message that had in fact been sent;
- every signal was skipped. A host (Comply 100) hands a query back to its
  raiser from a `message_posted` receiver and notifies people from
  `user_mentioned` and `thread_replied`, so the query stayed stuck and nobody
  was told about the reply. Nothing retried them.

Live updates are a convenience: an open page catches up on its next reload or
event. The signals carry the host's business logic. A failure of the first
must not cost the second. Comply 100's own websocket push already treats the
channel layer as best-effort, catching and logging failures.

## Options considered

- **Only catch the failure in `Broadcaster._send`.** Fixes the reported case,
  but a raising host receiver would still 500 the request after commit, and
  any other error in the broadcast step (the member query for the sidebar)
  would still skip the signals.
- **Only make the callback robust (`robust=True`).** The request no longer
  fails, but with one callback for both steps, a broadcast failure still
  skips every signal after it, which is the actual damage.
- **Send the signals with `send_robust`.** Changes what a raising receiver
  means for other receivers on the same signal, which hosts may rely on, and
  doesn't address the broadcast at all.
- **Best-effort sends, separate robust callbacks, signals first** (chosen).

## Decision

- **`Broadcaster._send` never raises.** A failed `group_send` is logged with
  `logger.exception("huddle.broadcast.failed", extra=...)` carrying `group`,
  `event_type`, `action`, `message_id`, `channel_id` and `thread_id`, so it
  reaches Sentry with a traceback and can be filtered in log search. Each send
  is guarded on its own, so one failing sidebar group doesn't stop the rest.
- **Every after-commit step is its own robust callback**, registered through
  a `_after_commit()` helper that calls `transaction.on_commit(callback,
  robust=True)`. Django logs an exception from a robust callback on
  `django.db.backends.base` and runs the next one.
- **Signals are registered before broadcasts** for posts, edits, deletions
  and restores. Callbacks run in registration order, so host receivers run
  first; a later broadcast problem can't skip them, and a raising receiver
  can't skip the broadcast.
- Within the signals step, the order and `send` semantics are unchanged: a
  receiver that raises still stops the signals after it in that step. Hosts
  should catch and log in receivers that may fail, as Comply 100's do.

## Consequences

- A channel-layer outage costs only live updates. The request succeeds, the
  signals fire, and each failed send is logged once per group (a post to a
  channel with many members logs one sidebar failure per member).
- A host receiver that raises after commit is logged instead of returning a
  500. This is a behaviour change, noted in the changelog; the message was
  already saved, so the 500 only misled the sender.
- Receivers now run before connected pages hear about the message. A host
  receiver that pushes its own websocket update for the message (a badge on
  the thread's root, say) can reach a page before huddle's `created` event
  does. The `created` event still follows, and pages re-read the message when
  it arrives, so nothing is lost; no in-repo code depends on the old order.
- No change to the websocket protocol or the public API. Hosts pick the fix
  up with the next release.
