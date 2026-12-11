# EBIL_CLAIMS: Solved Problems

Fix date: 2026-11-30. Each entry matches an ID in `problems.md`. Paths are relative to `EBIL_CLAIMS/` unless they start with the repo root.

**Verification**
- **Tests:** 57 automated tests pass.
  - Before this work, `tests.py` only queried the database at import time; there were no real tests.
  - Run them with `python manage.py test --settings=EBIL_CLAIMS.test_settings`.
- **Checks:**
  - `manage.py check` passes.
  - `makemigrations --check` reports no changes.
  - `collectstatic` succeeds in production mode.
  - `check --deploy` leaves only two opt-in HSTS flags.
  - `node --check` passes on every changed JS file.
- **Days pending on Postgres:** I ran the new days-pending SQL against the local Postgres database. It was a read-only query, and the values were correct.
- **Not tested in a browser:** nothing has been tested in a browser yet.

---

## ⚠️ Actions you must take

1. **Apply the migrations:** `python manage.py migrate`.
   - The migrations add `pg_trgm` and the search indexes.
   - They make PF unique and email unique (case-insensitive).
   - They add the forced-password-change flag.
   - If duplicate PFs or emails exist, the migration stops with a clear list. Fix those rows, then run it again.
2. **Rotate the secrets.** The old Docker image contained `.env`, so treat the following as leaked:
   - `SECRET_KEY` (W009 also says it is weak),
   - the database password,
   - the email password.

   Rebuild the image and delete the old images from every registry.
3. **Production environment variables:**
   - `DEBUG=False`
   - `SECRET_KEY=<new>`
   - `ALLOWED_HOSTS=your.domain`
   - `CSRF_TRUSTED_ORIGINS=https://your.domain`
   - `BEHIND_HTTPS_PROXY=True` (if TLS ends at a proxy)

   The full list is in the `settings.py` docstring. `DEBUG=True` is still set in your local `.env`, which is fine for development.
4. **Tests on Postgres:** the DB user has no `CREATEDB` right, so the tests run on in-memory SQLite. To run them on Postgres, grant that right and use `python manage.py test`.
5. **Existing users:** users who have never logged in are now forced to change their password at first login.

---

## Critical

| ID | Fix |
|---|---|
| C1 | `DEBUG` is read from the environment and defaults to **False**. `ALLOWED_HOSTS` comes from the environment and contains no `*`. With DEBUG off, the custom error pages are used, secure cookies are on and the bulk endpoint is closed. |
| C2 | `DEFAULT_RENDERER_CLASSES` is a list. A test runs a DRF view with `DEBUG=False`. |
| C3 | The first-time password change now requires the temporary password, a matching confirmation, a new password that differs from the old one, and Django's password validators. It also checks that the user really is flagged for a forced change. A missing field can no longer call `set_password(None)`. |
| C4 | Every DataTables column uses `DataTable.render.text()` or an escaping render. The confirm-changes list is built with `textContent`. User-management buttons no longer put `row.pf` into HTML. |
| C5 | `non_motor_claims.js` defines `showSwal`. After a successful add, the reset, reload and close run before the popup, in all three category pages. |
| C6 | New `.dockerignore` excludes `.env`, databases, the virtualenv, `.idea`, `.git`, scratch files and `test_settings.py`. The image runs **gunicorn** as a non-root user, and gunicorn is in `requirements.txt`. `collectstatic` uses a build-only dummy key. |
| C7 | The `Claim.objects.all().delete()` lines in `dump_or_test.py` are commented out and replaced with a read-only count. The file is excluded from the image. |

## High

| ID | Fix |
|---|---|
| H1 | Password validators run on change, first-time change, create user and update user. The JS checklists enforce every rule they show. |
| H2 | New DB flag `MoreUserDetails.must_change_password`, enforced by `ForcePasswordChangeMiddleware`, which is now enabled. Pages redirect to the change page and APIs return 403 until the password is changed. |
| H3 | OTP flow hardened:<ul><li>`secrets` is used for the OTP and the temporary password.</li><li>OTPs are stored hashed and expire after 10 minutes.</li><li>Five wrong guesses lock the code.</li><li>Sending is limited per email and per IP; confirming is limited per IP.</li><li>The response is the same whether or not the email exists.</li><li>No SMTP error text reaches the client.</li><li>The temporary password really expires after 24 hours (the middleware logs the user out).</li><li>Lookups never raise `DoesNotExist` or `MultipleObjectsReturned`.</li><li>The code is compared as a string.</li><li>The OTP email is sent in a background thread.</li><li>The temporary-password email is sent before the password changes, so a mail failure can't lock anyone out.</li></ul> |
| H4 | Exports write straight to the workbook with `strings_to_formulas=False` (tested). Numbers and dates are written as real numbers and dates. |
| H5 | The shared serializer `update()` saves the detail row for every category (tested). |
| H6 | The serializer is chosen from the stored category, and category changes are rejected. `tat_*`, `id` and the timestamps are read-only. Optimistic concurrency: an optional `expected_updated_at` returns **409** when someone else saved first, and the row is locked with `select_for_update`. Create/update needs an Admin or Sub-Admin role (`HasClaimsRole`). |
| H7 | Both sides fixed: the JS sends `null` for a cleared date, and the server also turns `""` into `null`. |
| H8 | The view always returns 12 months in calendar order, and the JS maps values by month name. The year is the current year (or `?year=`), and chart titles use it. |
| H9 | The bulk endpoint needs DEBUG **and** the Admin role. It is all-or-nothing in one transaction, capped at 1000 rows, and the duplicate key is gone. |
| H10 | `/test-download/` and `/io-testing/` and their views are removed. |
| H11 | The report detail endpoints filter by category and status and return **404 JSON** instead of a 500. The loading modal closes on every outcome, and on a 404 the table is redrawn. |
| H12 | The `sub-status` sort key is now `sub_status` (tested). |
| H13 | `/admin-directory-page/` requires login and the Admin role, and builds its own context. Admins are redirected there with a GET. |

## Medium

| ID | Fix |
|---|---|
| M1 | `days_pending` of 0 stays 0 everywhere. |
| M2 | Local dates are used everywhere:<ul><li>`validate_time` uses `timezone.localdate()` and handles datetimes.</li><li>Days pending is computed from the local date with a portable `DaysBetween` SQL function.</li><li>Timestamps are converted with `localtime()`.</li><li>The validators were removed from `created_at` and `updated_at`.</li></ul> |
| M3 | Every list query adds `id` as a tie-breaker. |
| M4 | Report pages are normal Django views with `login_required`, so an expired session redirects to the login page. |
| M5 | The dead `update_claim/<claim_id>/` route is removed. |
| M6 | `search_claim` uses the right serializer for each row, is paginated, limits the query length and returns 404 when nothing matches. |
| M7 | TAT values are recomputed on every save and cleared when their date is cleared. New cross-field rules: loss ≤ intimation, closure ≥ intimation, DV issued ≥ intimation, DV returned ≥ DV issued, and a closed claim needs a closure date. On edits, a rule only runs when one of its fields changed, so old rows can still be edited. The trends view can't crash on a null average. |
| M8 | Claim and detail rows are created in one transaction, and the detail is required (tested). Registration numbers are upper-cased on every save. |
| M9 | Exports tolerate a missing detail row (tested). |
| M10 | Overall settlement ratio = paid ÷ closed, and the per-underwriter "paid" count only uses closed claims. Overall TAT is weighted by claim and ignores nulls. Chart titles say "All time". Legend bands now match the colour thresholds. |
| M11 | Every claim page gets the five category counts from one query. Each card shows its own count. |
| M12 | Login rate limiting: 5 failures per user and 20 per IP in 15 minutes. All POSTs redirect (Post/Redirect/Get), including the password-change success and failure pages. Same-host `?next=` is honoured, and open redirects are blocked (tested). Email login only works when exactly one user has that email. |
| M13 | The username is set only at creation and no longer changes when a name is edited. Collisions return a 400 instead of an `IntegrityError`. |
| M14 | PF is `unique=True`. There is a case-insensitive unique email index plus a serializer check. A migration pre-check lists any duplicates. |
| M15 | Delete user:<ul><li>new `DELETE /api/delete-user/<id>/`; the old route still works;</li><li>users without a PF can be deleted;</li><li>deleting yourself or the last admin is blocked, and so is demoting the last admin;</li><li>a missing user returns 404, and exception text is no longer returned.</li></ul> |
| M16 | Role lookups are safe for users without `more_user_details`. `fetch_all_users` returns 403 instead of 302. |
| M17 | Missing `SECRET_KEY` raises an error in production. The following are now set: `CSRF_TRUSTED_ORIGINS`, an optional `SECURE_PROXY_SSL_HEADER`, `CSRF_COOKIE_SECURE`, `SECURE_SSL_REDIRECT`, HSTS, nosniff, the referrer policy, `X_FRAME_OPTIONS=DENY`, logging and `EMAIL_TIMEOUT`. The weak key itself must be rotated by you (see Actions). |
| M18 | `requirements.txt` is UTF-8, includes gunicorn and has no stub packages; those are in `requirements-dev.txt`. The `mypy_django_plugin` import is removed. |
| M19 | `tests.py` contains real tests and runs no queries at import. |
| M20 | 404 and 400 pages have correct content, the broken `<a>` is fixed, and the home link works (`/` in `500.html`). |
| M21 | No raw `responseText`, separate messages for each error, the email is kept for retries, "Resend code" re-POSTs with a 30-second cooldown, and no `console.log`. |
| M22 | DRF errors, including nested ones, are flattened into readable text. Non-JSON pages are handled. The form is reset only on success. |
| M23 | The detail endpoints return every field: DV, amount paid, cover type, claim trigger. The forms are filled from that response. |
| M24 | Cancel restores the closure date. Sub-status options are rebuilt after every programmatic change, and credit-life fills them on first load. |
| M25 | The Save and Confirm buttons are disabled while their request is in flight. |
| M26 | Every search box uses a 350 ms debounce on the `input` event only and skips unchanged text. |
| M27 | "Legal" is mapped, and unknown categories fall back to the raw value. |
| M28 | `autocomplete="new-password"`. |

## Low

**Backend**
- `views.py` was rewritten from about 2,800 lines to about 900.
  - Unused and shadowing imports are gone.
  - Shared helpers replace the copy-pasted export, list and detail code.
  - `create_claim` is now an alias of `add_new_claim`.
- Status codes and formats:
  - "Not found" returns 404.
  - `last_updated_at` is a local-time ISO string.
  - The `updated_at`/`created_at` copy-paste bug is gone.
  - The export filename comes from `FileResponse` and is quoted.
  - The f-string is valid on all Python versions.
- The sort comment matches the code.
- `length=-1` ("All") returns up to 1000 rows.
- `user_accounts` cleanup:
  - the dead `if user:` and `except` are removed;
  - a missing code returns 400;
  - `create_user` is POST only;
  - `update_user` is PATCH only.
- `admin_contacts_page` stays public on purpose (the login page links to it), with a comment saying so.
- URLs:
  - claim URLs exist once, under `/Home/`;
  - `/` redirects there;
  - old un-prefixed URLs and the old `&` report URLs return a 301 to the new ones;
  - the report URLs no longer contain `&`;
  - `search_claim` has a trailing slash.
- `forms.py` is documented. The Django admin now has `ClaimAdmin` (with the detail inline for the claim's category) and `MoreUserDetailsAdmin`.
- Imports in `models.py` are cleaned up, and the `"Testing ENV"` default is removed, so `circumstance` is required. Every form already sends it.

**Migrations**
- `0028` enables `pg_trgm` and adds the GIN trigram index on `name_of_insured` (and on `registration_number`). The index is declared in `Meta.indexes`, so `makemigrations` won't drop it again.
- `user_accounts/0003` adds the new fields, the unique constraints and the data steps.
- `0008` is now a no-op, since it backfilled a column that `0013` removes.

**Frontend (all three category pages, reports, all-pending, master, user_accounts)**
- Number and date formatting:
  - Amount Paid comma comparison fixed;
  - the minus sign is kept;
  - YYYY-MM-DD is parsed as a local date.
- No `response.json()` on HTML pages.
- Detail URLs have a trailing slash.
- Search and globals:
  - each search box has its own timer;
  - the implicit globals (`match`, `postPayload`) are now declared;
  - `encodeURIComponent` is used where `decodeURIComponent` was.
- All `console.log` and `console.table` calls that printed data are removed.
- Card-click navigation is bound once, in `master_template.js`.
- The resize handlers have a real 150 ms debounce.
- Avatar popups also close on an outside click or Escape.
- Password checklist:
  - the "passwords match" indicator is fixed and two empty fields are not a match;
  - it listens to the `input` event, so paste and autofill update the rules.
- Accessibility:
  - `<label for>` ids match their inputs;
  - the stray `</p>` is removed;
  - the eye toggles are keyboard-reachable `<button>`s;
  - the bfcache Back navigation re-enables the login button;
  - the hard-coded `aria-label` username is fixed.
- The clipboard copy has a `.catch` with a fallback.
- The legend wording matches the JS thresholds.
- `master_template.html` changes:
  - the favicon uses `{% static %}` with the correct MIME type (all templates);
  - `noindex, nofollow` (all templates);
  - DataTables loads with `defer`;
  - the unused `l10n` is removed.
- Removed files and tags:
  - deleted `flatpickr.*`, `problem_set_1.pdf` and the two empty JS files, and removed their `<script>` tags;
  - `legal_claims.js` is no longer loaded.
- Years come from `{% now "Y" %}` or the server.

## Memory and performance

| ID | Fix |
|---|---|
| P1 | `view_claim_api` and `search_claim` are paginated (max 100) and use `select_related`. `fetch_all_users` stays unpaginated: it is a short admin list. |
| P2 | Exports have no CSV step:<ul><li>XlsxWriter runs in `constant_memory` mode;</li><li>rows come from `.iterator()`;</li><li>the response streams through `FileResponse`.</li></ul>`DISABLE_SERVER_SIDE_CURSORS` is set for Supabase's PgBouncer. |
| P3 | Counts run without the annotation, and the second count is skipped when no filter or search is applied. Together with the debounce, this cuts most queries. |
| P4 | Trigram GIN indexes on `name_of_insured` and `registration_number` (migration 0028). |
| P5 | The trends view groups rows in a single O(N) pass. |
| P6 | `EMAIL_TIMEOUT=15`. The OTP email is sent in a background thread. The temporary-password email stays synchronous (with the timeout) for the safety reason in H3. |

## Known limits

- **Shared rate limits:** rate limits use the default `LocMemCache`, which keeps a separate count in each gunicorn worker. Configure Redis or the database cache if you need one shared limit.
- **Migration history:** the add/remove index churn (0003–0021) and the five-digit file names were left as they are. Renaming or removing migrations that are already applied would break `django_migrations` on existing databases.
- **Lost user data:** the role and PF data lost by migration 0027 can't be recovered by code.
- **Claim permissions:** any Admin or Sub-Admin can edit any claim. That is a business decision, and the `HasClaimsRole` permission in `claim_handling/views.py` is where to make it stricter.
