# Changelog

## 0.5.1 (2026-12-18)

Live updates are best-effort, and can no longer stop signals (ADR-0016).

- **A channel layer that is down no longer fails the write.**
  `Broadcaster` catches a failed `group_send`, logs it as
  `huddle.broadcast.failed` with `group`, `event_type`, `action`,
  `message_id`, `channel_id` and `thread_id`, and carries on. Previously a
  Redis blip while someone posted saved the message but returned a 500 and
  skipped the signals.
- **Signals go before broadcasts.** After a post, `message_posted`,
  `user_mentioned`, `reference_added` and `thread_replied` are sent before
  the `created` broadcast and sidebar updates; edits, deletions and restores
  likewise signal first. Hosts' receivers therefore run before connected
  pages are told about the message.
- **After-commit steps are robust.** The signals and the broadcast are
  separate `transaction.on_commit(..., robust=True)` callbacks, so an
  exception in a host receiver is logged by Django
  (`django.db.backends.base`) instead of reaching the request, and the
  broadcast still goes out. A receiver that raised used to turn the request
  into a 500 after the message was saved.

## 0.5.0 (2026-12-14)

Extension points, so a host can add behaviour to chat without overriding
huddle's templates or subclassing its views (ADR-0015). All three are off
until configured, so existing hosts are unchanged.

- **Composer extensions** (`HUDDLE_COMPOSER_EXTENSIONS`): a
  `huddle.composer.ComposerExtension` adds a form to the message and thread
  reply composers, per `ComposerContext` (user, channel, thread), or nothing
  (return `None`). Its `clean()` runs before the message is posted and
  `posted()` after, in the same transaction; either may raise the new
  `huddle.exceptions.PostRefusedError` to refuse the post. A refused message
  is not sent (or is rolled back), nothing is announced, and the composer
  comes back with the reason above it and every field kept.
- **Message decorations** (`HUDDLE_MESSAGE_DECORATORS`): a
  `huddle.decorations.MessageDecorator` adds badges to messages
  (`decorate_many()` once per page, `decorate()` for a single live message)
  and a panel atop a thread (`decorate_thread()`). `MessageView.decorations`
  holds them, and REST and websocket JSON payloads gain `decorations`.
- **Thread deep links:** `?thread=<message id>` on a channel URL opens that
  thread beside the channel; `huddle.links.thread_url()` builds the link.
  `ChannelView.thread_to_open()` and the `open_thread` context variable;
  `huddle/components/thread_opener.html` sits in the layout's thread aside.
- Templates: `composer.html` and `reply_composer.html` show
  `form.non_field_errors` and the new `{% composer_extensions %}` tag
  (`{% load huddle %}`); `thread_summary.html` and `message.html` include
  `message_decorations.html`; `thread.html` and `replied.html` include
  `thread_decorations.html`. If you override any of these, add the new
  includes to use the extension points.
- `HuddleViewMixin.submit_composer()` and `huddle.composer.ComposerSubmission`
  post a composer's forms; `ChatPayloads.message()` now uses the single-message
  lookup.
- New exceptions for bad settings entries: `InvalidExtensionError`,
  `InvalidExtensionNameError`, `DuplicateExtensionNameError`.

## 0.4.0 (2026-11-05)

- Reference resolvers choose their trigger character (ADR-0014). Set
  `trigger = "!"` on a `ReferenceResolver` subclass and its objects are typed
  as `!0004`; the default stays `#`, so existing hosts are unchanged. Several
  resolvers may share a trigger, and a typed code is only searched for and
  resolved by resolvers with its trigger.
- Triggers are checked when the registry is built: one character that isn't a
  letter, digit, `_` or whitespace (`InvalidReferenceTriggerError`), and not
  `@`, `<` or `>` (`ReservedReferenceTriggerError`).
- Stored bodies keep `<#kind:id>` for every trigger, so there's no migration
  and old messages keep rendering, even after a trigger changes.
- The composer reads the configured triggers from
  `data-reference-triggers`, sends `?trigger=` to the reference search, and
  inserts picks with their trigger. The search view and the API's
  `references/` endpoint accept `?trigger=` (absent means every resolver).
- `Reference` has a `trigger` field and a `typed` property (`!0004`). The REST
  API and websocket JSON include `trigger` in each reference.
- `label()` defaults to the trigger and the code, and the unavailable
  placeholder (`!unavailable`, `!unavailable-N` when editing) uses the trigger
  of its kind.
- Internal: `MessageMarkup` takes the registry, `reference_codes()` is now
  `typed_references()` (returning `#T1`, not `T1`), and `encode()`'s
  `references` are keyed by the typed form. `ReferenceRegistry.search()` and
  `resolve_codes()` take a `trigger` keyword.
- The example project adds `Milestone` and a `!M1` `MilestoneResolver`.

## 0.3.1 (2026-11-02)

- Fixed "Reply in thread", Edit and Delete doing nothing on a message you
  had just sent, until the page was reloaded (ADR-0013). The sender receives
  their new message twice (the reply to their own post and the channel
  broadcast). `huddleReplaceExisting` swapped the second copy in with a plain
  DOM `replaceWith`, which htmx never processed, so the copy's buttons were
  inert. It now calls `htmx.process()` on the node it swaps in.

## 0.3.0 (2026-11-02)

- Deleted messages are recorded (ADR-0012). `ChatService.delete_message()`
  now writes a `MessageDeletion` with the original text, mentions,
  references and who deleted it, and returns it. Thread replies are covered.
- New `ChatService.restore_message(user, message)` undoes the latest
  deletion: the text, mentions and references come back, without notifying
  anyone again.
- New policy hooks `can_restore_message` and `can_view_deletions` (default:
  whoever manages the channel).
- New signals `message_deleted` and `message_restored`.
- New `MessageDeletion.objects.in_channels(channels)` and `.unrestored()`
  for audit pages.
- Migration `0003_message_deletion`.

## 0.2.2 (2026-10-31)

- The "No messages yet" placeholder now disappears as soon as the first
  message arrives, whether it was sent live by someone else or posted by you.
  A CSS rule hides it once a message follows it, and the after-swap handler
  also removes it for browsers without `:has()`.
- Fixed a flaky view test (`TestPages::test_pagination`, about 1 run in 30):
  it searched the page for two-character message bodies such as `m2`, which
  the random CSRF token sometimes contained. It now checks each message's
  element id. Test-only change; no package behaviour changed.

## 0.2.1 (2026-10-31)

- Typed full names mention: `@Ben Atkinson` (case-insensitive) mentions the one
  mentionable user with that display name, without picking. The longest name
  wins (`@Ann Lee` over `@Ann`), a name must end at a word boundary
  (`@Ann Leeds` is not Ann Lee), and a name shared by several people mentions
  nobody. Still governed by `HUDDLE_FREE_TYPED_MENTIONS` (on by default).
- The composer's `@` autocomplete keeps narrowing across spaces (`@Ben A`). A
  multi-word query with no match shows nothing rather than "No matches".
- Edits keep links whose text remains. An existing mention or reference whose
  `@Name`, `#code` or `#unavailable-N` text is still in the edited text is
  kept verbatim, even if the editor can no longer see it; removing the text
  removes the link and its `MessageReference` row. References the editor can't
  see now show as numbered `#unavailable-1`, `#unavailable-2`… in the edit box
  (previously a single `#unavailable` that was dropped on save). This applies
  to the HTML edit form, REST `PATCH` and `ChatService.edit_message()`. New:
  `ChatService.kept_links()`, `MessageMarkup.editable_forms()`,
  `ChatRenderer.editable_links()`.
- The HTML edit form only pre-picks mentions of people who are still
  mentionable, so editing a message that mentions someone who has since lost
  access no longer fails validation.

## 0.2.0 (2026-10-31)

- `#` references to host objects. Register `huddle.references.ReferenceResolver`
  subclasses in `HUDDLE_REFERENCE_RESOLVERS`; `#codes` are resolved for the
  sender and stored as `<#kind:id>` tokens, and each viewer's permission is
  re-checked at render time. Unknown or forbidden codes stay plain text and
  hand-typed tokens cannot forge a reference. With no resolvers configured,
  `#` stays plain text as before.
- `huddle.models.MessageReference` rows (migration `0002`), with
  `for_target()` and `visible_to()` lookups, and the `reference_added` signal.
- `#` autocomplete in the composer (`huddle:references`,
  `components/reference_results.html`), `GET /channels/{id}/references/` and
  `reference_ids` in the REST API, and a `references` list in message payloads
  (REST and websocket JSON).
- `ChatService.post_message()` and `edit_message()` take `references=`;
  `ChatService.encode()` exposes the encoding step. `MessageView` gains `text`
  and `references`.
- Free-typed `@handles`: the display name without spaces or the email local
  part mentions that user without picking; ambiguous handles mention nobody.
  Turn off with `HUDDLE_FREE_TYPED_MENTIONS = False`.

## 0.1.0 (2026-10-31)

First release.

- Channels (public and private), direct and group messages, one-level threads, @mentions.
- `ChatPolicy` permission hook with scoped channels.
- `ChatService` for every write, with `message_posted`, `user_mentioned` and `thread_replied` signals.
- htmx UI built from overridable component templates.
- Websocket consumer (HTML or JSON mode) and `HuddleConsumerMixin`.
- Optional REST API (`django-huddle[api]`).
