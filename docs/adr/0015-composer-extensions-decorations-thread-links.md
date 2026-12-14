# ADR-0015: Composer extensions, message decorations and thread deep links

- **Status:** Accepted
- **Date:** 2026-12-14
- **Builds on:** ADR-0005 (overridable components and API), ADR-0007
  (pluggable reference resolvers), ADR-0014 (per-resolver reference triggers)

## Context

Comply 100 adds "queries" to its chat: a tick on the composer that turns a
message into a question with a ball in court, a refusal when the message
doesn't qualify, a badge on the question's thread, a panel at the top of the
thread with accept and close buttons, and notification links that open the
thread. Huddle 0.4.0 had no way to do any of that, so the host had to:

- override `composer.html` and `reply_composer.html` to post to its own URLs;
- subclass `PostMessageView` and `ReplyView` to read its extra form;
- override `thread_summary.html`, `thread.html` and `replied.html` to draw the
  badge and panel, with a template tag doing a database lookup per message
  for websocket fragments;
- add `?thread=` handling to its channel view.

Every one of those overrides copies huddle markup, so any change to those
templates in a later huddle release silently breaks the host. The request was
for generic extension points, with nothing about queries in huddle.

## Options considered

- **Signals** (`pre_message_post`, ...). A receiver can't add fields to a form,
  and refusing through a signal means raising out of `send()`, which reads
  badly and has no place to put the form errors. **Rejected.**
- **More overridable blocks in the templates.** Still leaves the host
  subclassing views to read its fields, and copying blocks to fill them.
  **Rejected.**
- **One "plugin" class with every hook.** Composer fields and message badges
  are unrelated: a host may want one without the other. **Rejected.**
- **Two settings-registered class lists, in the style of
  `HUDDLE_REFERENCE_RESOLVERS`** (chosen): `HUDDLE_COMPOSER_EXTENSIONS` and
  `HUDDLE_MESSAGE_DECORATORS`, each entry a subclass with a unique `name`,
  loaded and checked once and cached until the setting changes. Plus
  `?thread=` handled by huddle's own `ChannelView`.

## Decision

### Composer extensions

- `ComposerExtension.get_form(composer, data)` returns a form for a
  `ComposerContext` (user, channel, thread) or `None`. The host decides per
  place: different labels in a thread, nothing in direct messages.
- The form is bound to the same POST as `MessageForm`. Huddle doesn't prefix
  it, so a host can keep its own field names (and test assertions); the docs
  say which names are taken.
- `ComposerSubmission` checks every form, then in **one transaction** calls
  each `clean()`, posts through `ChatService`, and calls each `posted()`.
  Either may raise `PostRefusedError`. Because `ChatService` sends signals and
  broadcasts on commit, a refusal from `posted()` rolls the message back with
  nothing announced, so a host can do its checks after the message exists
  (for example under a row lock) without a half-posted state. Both views
  (post and reply) go through it.
- The refusal is a non-field error on `MessageForm`, shown above the composer;
  the bound extension forms go back in the context as
  `composer_extension_forms`, so every field keeps its value.
- Forms are drawn by an inclusion tag, `{% composer_extensions channel thread %}`,
  not by view context. Hosts render the composer from their own contexts (a
  chat panel on another page, say), and the tag works anywhere `viewer` or
  `request` is in the context.
- Extensions only apply to the HTML composers. The REST API and
  `ChatService.post_message()` are unchanged; a host that wants the same rules
  there can call its own service.

### Message decorations

- `MessageDecorator.decorate_many(viewer, messages)` returns `{pk: value}` for
  a page; `decorate(viewer, message)` handles a single message (defaulting to
  the batch call). `ChatRenderer.message_views()` uses the batch call and
  `message_view()` the single one, so a page costs one call per decorator and
  a websocket push one cheap lookup. Values are per viewer, like the rest of
  the render (ADR-0003).
- A top-level message's decorations are drawn inside its thread summary.
  That element is already redrawn out-of-band on every live reply, so a badge
  that depends on the thread's replies stays current with no new event type.
  A reply's decorations sit under its text.
- `decorate_thread(viewer, thread)` gives a panel at the top of the thread,
  wrapped in `#huddle-thread-decorations-<pk>` and redrawn out-of-band in the
  reply response. It is not pushed over the websocket: the panel may carry
  forms that need the viewer's CSRF token, which a websocket render doesn't
  have.
- `payload(value)` puts decorations into the REST and websocket JSON
  (ADR-0005: three outputs kept in step), under the decorator's `name`.

### Thread deep links

- `ChannelView.thread_to_open()` reads `?thread=` through `OpenThreadForm`
  and looks the message up in the (already visible) channel; a reply opens its
  parent's thread, anything else opens nothing. `thread_opener.html` loads the
  thread with htmx on page load.
- `huddle.links.thread_url(message, channel_url=None)` builds the link, with a
  `channel_url` for hosts that mount the channel view at their own URL.

## Consequences

- A host can add fields, refusals, badges, panels and thread links without
  copying any huddle template or view; huddle stays free of host concepts.
- Hosts that already override `composer.html`, `reply_composer.html`,
  `message.html`, `thread_summary.html`, `thread.html` or `replied.html` must
  add the new includes to use the hooks. Hosts that don't are unaffected.
- With no extensions configured, the only visible change is an empty
  `#huddle-thread-decorations-<pk>` element in each thread panel.
- Refusing in `posted()` costs a rolled-back insert; doing cheap checks in
  `clean()` avoids it.
