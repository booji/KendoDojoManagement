# Coding standards

Read at review time, and before writing UI.

## UI Conventions

### Desktop Layout
Pages use full-width layout with `px-4` padding. No `max-w-*` constraint on page wrappers — content fills the available space beside the sidebar. Use responsive grid (`md:grid-cols-2`, `md:grid-cols-4` etc.) to structure content on wider screens rather than capping width.

### Shared Components
Before writing markup in a page, look in `frontend/src/components/ui/` and
`frontend/src/components/`, and use what is there:

| For | Use |
|---|---|
| Buttons, inputs, checkboxes, visible tables | `Button`, `Input`, `Checkbox`, `Table`, not the raw element |
| The whole of a signed-out page | `AuthCard` |
| Page title and its actions | `PageHeader` |
| A headed block within a page | `Section` |
| Nothing to show | `EmptyState` |
| Status and tags | `Badge` |
| Copy to clipboard | `CopyButton` |
| Check in to a Session | `CheckInButton` (`compact` in a table row) |
| A Member's Membership Status, Coach and First Aider | `StatusBadge`, `RoleBadges` (`MemberBadges.tsx`) |
| The colour of a Session Type | `SessionTypeDot` |
| A Markdown text field with a preview | `MarkdownField` |
| Asking before an action | `ConfirmDialog` |
| The Add Member and Edit Member fields | `MemberFields` |
| A Member's Grade and Grade History | `GradeCard` (`mode` says what the viewer may do) |
| A boxed warning | `Notice` |
| Inline "Saved!" or similar | `SuccessText` |
| An error message | `ErrorText` (`size="sm"` for inline use) |

A raw element is fine where the shared one does not fit, such as a calendar
cell or the visually hidden table behind a chart.

When a second page needs the same piece of UI, move it to
`frontend/src/components/` and use it from both, rather than copying it.
Copies drift: one of three check-in buttons lost its error message (#670).
Forms that only look alike but follow different rules stay separate.

The change that adds a shared component also adds it to the table above.

### Tables
A row's actions stay in view, with no sideways scroll, from 768px up, where the
sidebar and the Admin Settings menu leave a table as little as 210px. Bring in
columns with `FROM_LG` and `FROM_XL` and wrap free text with `WRAP_ANYWHERE`
(`frontend/src/components/ui/table-classes.ts`). What a hidden column held must
still be on the row's own page or dialog, or labelled in the first cell. Cover
the table in `backend/tests/test_e2e_table_widths.py`.

### Error Messages
Get the text of a caught error from `errorMessage(err, fallback)` in
`frontend/src/api/client.ts`; do not hand-roll a `"message" in err` check.
Code that branches on the HTTP status narrows with `isApiError` instead. Show
an error on the page with `ErrorText`, which carries `role="alert"` so screen
readers announce it; do not write the paragraph by hand.

### Status Colours
Success, warning, info and error use the `success`, `warning`, `info` and
`destructive` tokens (#214), never a Tailwind palette class such as
`text-green-600`. The tokens carry their own light and dark values.

On a tint of the same colour, such as `bg-success/10`, the text takes the
`-on-tint` token (`text-success-on-tint`) or `text-foreground`: the status
colour itself falls below WCAG AA there (#682).

Fade a table row with `text-muted-foreground`, not `opacity-*`: opacity also
dims the row's `Badge` below AA, and its controls.

### Dismissing Dialogs
Dialogs do not close on an outside click; menus and sheets do. A stray click
must not throw away a half-filled form or a one-time secret, so the `Dialog`
wrapper (`frontend/src/components/ui/dialog.tsx`) sets
`disablePointerDismissal` for every dialog — do not override it per dialog.
Esc, the ✕ button and Cancel still close a dialog, except while its write
runs: closed then, a refusal would never be seen. `ConfirmDialog` and
`GradeCard` do it.

### Button Ordering (macOS HIG)
Action buttons are right-aligned (`justify-end`). Order left-to-right: most destructive → least destructive → primary/safe action. Example: `Cancel Series` | `Cancel Session` | `Edit`. The default/safe action always sits rightmost.

**Confirm dialogs are the exception.** A dialog that confirms an action the user just chose puts `Cancel` leftmost and the confirming action rightmost, even when that action is destructive: `Cancel` | `Delete permanently`. This is the HIG alert rule (Cancel on the leading side, the action on the trailing side); on small screens `DialogFooter` stacks them with Cancel at the bottom. Build it with `ConfirmDialog` (`frontend/src/components/ConfirmDialog.tsx`), which owns this order, the busy state and the inline error; do not write one out by hand. It gives Cancel the initial focus so Enter on open never confirms. This follows the WAI-ARIA APG (focus the least destructive action) rather than the HIG's "no default button", which has no web equivalent short of focusing nothing. The exception: a dialog with an input, such as type-to-confirm, is written out with `Dialog` and lets the input take focus instead. A destructive option that is *not* the dialog's main action still goes leftmost: `Discard` | `Cancel` | `Save`.

## Backend Conventions

### Feature Packages
Each feature is a package under `backend/app/<feature>/`, split by layer:

- `router.py`: the FastAPI routes
- `schemas.py`: Pydantic request and response models
- `db_models.py`: SQLAlchemy tables
- `repository.py`: data access
- `dependencies.py`: the `Depends` providers that wire the above together

`schemas.py` follows the common FastAPI convention, where `models` would read as
database tables. Extra modules (`service.py`,
`lifecycle.py`, `check_in.py`) are fine when they hide real logic; do not
add one only to forward calls.

### Repositories
Data access sits behind a `typing.Protocol` named `Abstract<Thing>Repository`,
implemented by `Sql<Thing>Repository` over an `AsyncSession`. Routes and
services depend on the Protocol, never the SQL class, so tests swap in the fakes
in `backend/tests/fake_repositories.py`. The SQL class is built in
`dependencies.py` by a `get_<thing>_repo` provider that takes the unit of work.

Repositories return **records**, never a `dict[str, Any]` or a bare `dict`,
which switch the type checker off. `DojoSettingsRecord`
(`app/settings/repository.py`) is the reference:

- A model named `<Thing>Record`, declared in the repository module, on the
  `Record` base (`app/core/record.py`). The base freezes it and keeps the input
  out of validation errors. A field that holds a secret, such as a
  `token_hash`, is `Field(repr=False)`.
- It holds plain values. A date or time that the API sends as stored is a
  string in the format it sends. One that code compares or computes with (an
  expiry, `last_used_at`, `anonymised_at`) is a `datetime`, and the router
  formats it.
- One `_to_record` maps the row, field by field. The record's fields have no
  defaults, so a column the mapper forgets raises.
- The fake in `fake_repositories.py` returns the same record.
- Callers read attributes. A record has no `[...]` or `.get`; code that needs
  field names at runtime, such as `changed_fields`, takes `model_dump()`.
- A record is not a response. The router builds a model from `schemas.py` field
  by field, so a `token_hash` stays behind unless someone names it. The mapper
  is `_to_response`, or `_to_<thing>_response` where a router has several.
- A repository refuses with its own exception, such as `MemberEmailTaken`,
  never a `ValueError`: Pydantic's `ValidationError` is one, so a route that
  catches it reports a mapping bug as the user's mistake.
- Writes still take the dict from `PartialUpdate.changes()`, which keeps "left
  out" and "null" distinct.

The existing frozen dataclasses (`AccountRecord`, the facts in
`app/reports/facts.py`) are fine as they are: the type checker checks them too.

`backend/tests/test_repository_conventions.py` enforces the return types and
`test_records.py` the base.

### Unit of Work
A request's transaction is the `AbstractUnitOfWork` from `app.dependencies.get_uow`.
The route commits through `uow.commit()`; repositories never commit. The one
exception is `SqlAuthSessionRepository.slide`, which commits because it runs in
the auth guard before any route, and its docstring says why. A new exception
needs the same justification in its docstring.

### Dependency Aliases
A router declares its dependencies once, as `Annotated` aliases at the top of
the module, and route signatures use the aliases:

```python
_Repo = Annotated[AbstractMemberRepository, Depends(get_member_repo)]
_UoW = Annotated[AbstractUnitOfWork, Depends(get_uow)]
_Admin = Annotated[AccountClaims, Depends(REQUIRE_ADMIN)]
```

### Authorization
Every route states who may call it in its signature, with a guard from
`app.auth.guards`: `REQUIRE_ADMIN`, `REQUIRE_MEMBER`, `require_role(...)` or
`require_passkey_enrolment`. Do not check roles inside the route body. Only
routes a caller reaches without a session go unguarded: the health check,
first-admin setup (`app/routers/setup.py`), the auth entry points in
`app/auth/router.py` (passkey login, invite and recovery redemption, logout),
`GET /branding` (the sign-in page shows it) and the iCal feed (calendar apps
cannot sign in; it serves only an allowlist of fields). A new unguarded route
needs a stated reason. `GET /session-types` is unguarded with none, pending
#620.

A route about one Member takes them, already resolved and checked, from
`app.members.access` (#713), and that dependency is then its guard:

| The route is about | Depends on |
|---|---|
| The Member in the path, for an Admin or that Member | `member_for_admin_or_self` |
| The Member in the path, for an Admin only | `member_for_admin` |
| The caller's own Member, with none in the path | `own_member` |

Never load the path's Member or compare them with the caller in the route
body. A Member gets the same 403 for an unknown id as for someone else's. A
route that refuses in its own words, or admits other callers, builds a
dependency in its router on `own_member_in_path`, as proposing a Grade does.
A route that needs the caller's claims as well, for an actor id, still names
its `_Admin` or `_Member` alias. Updating and erasing a Member take
`REQUIRE_ADMIN` and get their 404 from `MemberLifecycle`. Approving and deleting
a Grade entry look it up by Member id and answer for the entry. Add a new
`/members/{member_id}` or `/accounts/me` route to the table in
`backend/tests/test_member_access.py`, which fails until it is there.

### Field Visibility
A field one audience must not see is kept out by that audience's response
model, never by blanking or deleting a key before returning a dict. The route
declares the model (`response_model` or a typed return), so a field the model
does not list cannot be sent. The iCal feed's `FeedSession`
(`app/sessions/ical.py`) and `MemberSessionInstanceRead` are the references. A
`response_model` union does not choose by audience, so a route serving two
audiences serializes with the model it chose and returns that response:
`SessionReader` chooses, `app/sessions/router.py` serializes.

### Admin Audit Events
An Admin's write to member personal data or Dojo settings, and every export,
logs a `log_admin_event` (`app.core.security_logger`, #460). An edit records
the field names from `changed_fields`, never their values: the values are the
personal data being audited. Other security-relevant events go through
`log_security_event`. A CLI command that logs one does so inside
`events_to_app_log()`: its own stdout never reaches the container's log (#724).

### Async and Tooling
Routes, repositories and the unit of work are `async`. Python 3.13. Ruff
(`E`, `F`, `I`, `UP`, line length 88) must pass both `ruff check` and
`ruff format --check`; CI enforces both.
ty is the type checker: `uv run ty check app` must exit 0, and CI enforces it
(#618). Suppress with `# ty: ignore[rule]` only where ty is wrong, with a
one-line reason.

### Docstrings and Comments
A docstring or comment says why, not what: the constraint, the trade-off, or
the case that is easy to break. Cite the issue that made the decision (`#340`).
