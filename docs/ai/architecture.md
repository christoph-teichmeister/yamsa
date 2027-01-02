# Architecture

## Project Structure

The project is a Django monolith rooted at `manage.py`. Domain-specific logic lives inside `apps/`, e.g.
`apps/transaction`, `apps/room`, and `apps/account`; each app contains its own `models`, `views`, `templates`, and
`tests`. Shared templates belong in `apps/templates`, shared assets in `apps/static/`; compiled artefacts land in
`apps/staticfiles/` and `apps/static/bundles/`. Developer tooling scripts sit in `scripts/` and container assets in `Dockerfile`, `docker-compose.yml`,
and `entrypoint.sh`. Documentation lives in `docs/`.

Settings are the package `apps/config/settings/` (`DJANGO_SETTINGS_MODULE=apps.config.settings`). `__init__.py`
star-imports the parts in a fixed order: `base` (paths, env, apps, middleware, storage, templates), `security`
(CSP, cookies, sessions, axes, passkeys), `logs` (logging, release, Sentry), `mail`, `pwa`, `integrations`
(ambient toolbox, web push, maintenance), `testing` (pytest and Playwright overrides) and `debug` (DEBUG-only apps).
A new setting goes into the part it belongs to, reading earlier parts through explicit `from apps.config.settings.<part>
import ...` lines; do not reorder the imports in `__init__.py`.

## Coding Style & Naming Conventions

Follow Python's 4-space indentation and keep modules typed where practical. Use `snake_case` for functions, `PascalCase`
for classes, and `SCREAMING_SNAKE_CASE` for settings. Run `uv run ruff check --fix .` before committing; it handles
import order, linting, and selected auto-fixes. Templates must pass `uv run djlint apps --reformat`; lean on
Tailwind utilities (`flex`, `px-2`, `gap-2`, etc.) and HTMX attributes instead of custom CSS whenever
possible. Keep static JS modular inside `apps/static/js/`; styling is Tailwind plus plain CSS (`apps/static/*.css`,
`apps/static_src/tailwind.css`), there is no SCSS. **Edit canonical static assets under `apps/static/…`
(e.g., `apps/static/js/navigation.js`) and let hashed copies in `apps/staticfiles/` be generated artifacts.**

Avoid module-level `__all__` exports; we prefer importers to rely on explicit names so tooling can track usage without
additional declarations. Never use relative imports inside the apps — prefer absolute imports anchored at the project
root (e.g., `from apps.transaction import models`).

## Design System & UI Concepts

- Tailwind CSS 4 is the design system, and [`design.md`](design.md) is its reference: the palette, the canonical
  class strings for every pattern, and the rules a page has to follow. Reach for a utility before custom CSS.
- Layouts should feel airy: a page section is `@container mx-auto flex w-full max-w-3xl flex-col gap-4`, its
  contents sit in a sheet or in cards, and emphasis comes from `shadow-card`.
- Primary CTAs are full-width or paired buttons with icons (`{% icon %}`) and consistent spacing (`gap-2`). Avoid duplicate
  actions; prefer a single, well-labeled button per task.
- Content blocks stack, and widen with a container query (`@lg:grid-cols-2`) rather than a viewport breakpoint, so a
  partial reads the space it was actually given.
- Keep typography calm: headings use `font-semibold`, supportive text is `text-sm text-ink-muted`; badge colours
  convey status through the `success-*`/`warning-*`/`danger-*` token pairs.
- When using HTMX, ensure loaders target `#body`, and actions that mimic navigation also manage scroll restoration (see
  `apps/static/js/navigation.js`).
- Wherever a user's name appears, their avatar comes from `shared_partials/_user_avatar.html` (classes `.avatar`,
  `.avatar-sm|-lg|-square|-pair` in `apps/static/customClasses.css`). It takes values, not a user, and falls back to the
  initial when `avatar_url` is empty. Read the picture through `User.avatar_url` — never `profile_picture.url` — because
  that property caches the storage existence check and narrows the Cloudinary URL to thumbnail size; `profile_picture_url`
  stays the full-size variant for the profile page.

## Forms vs Views — Separation of Concerns

`ModelForm.save()` must only validate and persist data to the database. It must not:

- Own a `transaction.atomic()` boundary — that belongs in the view's `form_valid()`
- Call `handle_message()` or trigger any other side effects

Side effects (event dispatch, notifications, debt recalculation via `handle_message`) belong in the view's
`form_valid()`, called **after** the `transaction.atomic()` block exits. This ensures downstream handlers (e.g. webpush
HTTP calls) never hold the DB connection open inside an atomic block, which would cause consecutive requests to block or
fail (see #333).

```python
# ✅ Correct pattern in form_valid()
def form_valid(self, form):
    with transaction.atomic():
        self.object = form.save()
    handle_message(SomeEvent(context_data={...}))  # after atomic, connection is free
    return super().form_valid(form)
```

## Deleting a transaction: soft delete with an undo window

`ParentTransaction.deleted_at` is set while a delete can still be undone
(`DELETE_UNDO_SECONDS` shown in the toast, plus `DELETE_UNDO_GRACE_SECONDS` on the server). The first manager,
`objects`, hides those rows, and `ChildTransaction.objects` hides the shares of such a transaction; both are what
related managers and the admin use, so a new query is safe by default. `all_objects` sees everything and is for
`TransactionDeletionService`, the category cleanup (a PROTECTed category) and the delete event's context only.

Two things bypass the manager and must filter themselves: aggregates over the reverse relation
(`Max("parent_transactions__paid_at")` in `RoomQuerySet`, see `LIVE_TRANSACTION`) and `Category.objects.filter(transactions__...)`.

`TransactionDeletionService` owns the lifecycle. `trash` recalculates the debts and tells nobody; `restore` undoes it;
`finalise_expired` deletes the rows and then fires `ParentTransactionDeleted`, which is what writes the news item and
sends the push. An undone delete therefore never reaches anybody. Nothing runs on a timer: the room's transaction
list and the next delete finalise that room's expired rows, and `manage.py purge_deleted_transactions` does all rooms
(schedule it every few minutes if notifications must not wait for the next visit).

A toast can carry one action (`ToastQueue.add_with_action`): the button POSTs to the given URL, the timer pauses on
hover and focus, and the text wraps.

## PWA and web push

`django-pwa-courier` (git dependency, pinned to a commit) provides the manifest, the base service worker (install,
push, notification click), the `PushSubscription` model, the subscribe endpoint, `Notification(...).send_to(user)`
and the template tags. yamsa adds:

- `apps/templates/django_pwa_courier/pwa/load_meta_data.html` replaces the package's meta tags
- `core/partials/_push_notifications.html` ties the profile toggle (`notificationsEnabled`) to `pwaCourier`
- `apps/core/tests/test_push_security.py` holds the guarantees a package update must keep (CSRF, SSRF, endpoint
  owner, timeout)
- `apps/core/pwa_courier_messages.py` keeps the package's messages translatable; a package update that changes
  one needs the new text there

## Offline: what the app promises without a connection

Three pieces, in `apps/core` and `apps/static/js/offline.js`:

**The service worker** (`core/pwa/serviceworker.js`, rendered by `ServiceWorkerView`, extends the one of
`django-pwa-courier`) keeps two
caches. Assets go to `yamsa-cache-v<version>`, shared by everyone. Documents go to
`yamsa-pages-<version>-<scope>`, where the scope comes from `PwaScopeHeaderMiddleware` and names
the signed-in account. Only one page cache exists at a time — that is how the worker recognises
its own while offline, when it has no session to ask. Both are network-first: the cache is the
fallback, never the source.

**The page** reports its scope on every load and after every htmx swap, which is what makes a
sign-out drop the previous account's pages (a sign-out is an htmx request the worker never sees).
It also asks the worker to warm the room from `room:offline-manifest` — the dashboard tabs plus the
expense form. The worker does the fetching, because a `fetch()` the page makes is not a navigation
and would not be recognised as a document.

**The outbox** (`apps/static/js/outbox.js`, IndexedDB) holds an expense entered without a
connection. The page writes it, the worker replays it — a queue that only drains while a tab is
open is not a queue. The replayed body is the one the form would have posted, against the same
view, so there is no second write path to keep in step.

The cache names carry a version, and a deploy that leaves it unchanged keeps every browser on the
release before. It comes from the `RELEASE` setting, which Sentry is initialised from as well —
one name for both readers, so a third source cannot reach one and miss the other. `RELEASE` is
`RENDER_GIT_COMMIT` and nothing else: Render sets it on every deploy of a git-backed service, in
the build and in the runtime environment, so nothing has to be configured for it to be right.
Somewhere without it — a Docker deploy, a working copy — it is empty, and each reader falls back
on its own: Sentry to its reading of the `SENTRY_RELEASE` environment variable, the service worker
to a hash of the asset manifests.

Things that will bite you here:

- **`Vary`.** Django answers these pages with `Vary: Cookie, Accept-Language`. A warmed page is
  fetched by the worker rather than by a navigation, so the two never agree on those headers.
  Every read of the page cache passes `ignoreVary: true`; what `Cookie` separates is the account,
  and the cache is already partitioned by exactly that.
- **The offline stand-in reports no scope.** It is precached without an account and then shown for
  any page that cannot be reached. Reporting a scope read as a sign-out, and one unreachable page
  emptied the whole cache.
- **Warming makes GETs repeat.** A request that only fills the cache carries
  `PREFETCH_HEADER_NAME`; anything that changes state once on a GET — the reminder heartbeat, the
  one-shot import hint — checks for it and stands down.
- **`client_request_id` is minted per submission, not per form.** The form is served from the
  cache, so every expense entered offline starts from the same copy; the outbox overwrites the
  rendered id with its own. `ParentTransaction.client_request_id` is unique, and
  `TransactionCreateView` answers a replay with the first submission's outcome and no second event.
- **Background Sync does not exist on iOS.** The queue drains there when the app is opened again,
  not before. The pending strip says so where `SyncManager` is missing, and nothing in the UI words
  a queued expense as sent.

## MCP server (`apps/mcp`)

`POST /mcp` lets an AI assistant read the caller's own data: a hand-written, stateless JSON-RPC view
(MCP revision 2026-07-28 plus the `initialize` handshake of older clients), no SDK and no ASGI.

- Auth is a personal bearer token (hashed, expiring, revocable), never the session. Access is per
  account: `User.mcp_enabled`, set in the admin; guests never.
- A password change or reset revokes all of the account's tokens; switching the flag off deletes them.
  `User.save()` and `UserQuerySet.update()` enforce both, so no view has to.
- Rooms are reached through membership only (`McpRoomDataService._rooms`). `visible_for` hands
  superusers every room and must not be used here.
- Serialisers name each field. No e-mail, PayPal name, receipt or share link leaves.
- Nothing under `/mcp` may log tokens, arguments or results; `sentry_scrubbing.py` strips its error
  events, and `apps/config/sentry.py` keeps its requests out of tracing. That module also lists what
  Sentry may collect at all; `test_sentry_privacy.py` checks what actually leaves the process.
- Read-only. Writing tools and OAuth are later stages (issue #553).
