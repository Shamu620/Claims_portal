# Backend contract after the fixes (for frontend work)

Read `problems.md` at the repo root for the full list of issues. The backend (Python) is being rewritten in parallel by someone else; do NOT edit any `.py` file. This file describes what the backend WILL do, so the frontend must match it.

## URLs
- All claim pages and claim APIs live under `/Home/` only (e.g. `/Home/api/update-claim/<id>/`). The bare `/` redirects to `/Home/`. Old un-prefixed page URLs redirect to `/Home/...`. JS already uses `/Home/api/...` — keep that.
- Detail endpoints now have trailing slashes; always call them WITH the slash:
  - `/Home/api/motor-claim-details-one/<id>/`, `/Home/api/non-motor-claim-details-one/<id>/`, `/Home/api/credit-life-claim-details-one/<id>/`
- Report detail endpoints: `/Home/api/{total|closed|pending}-claims-details-one/<id>/<category>/` — use `encodeURIComponent` (not decode).
- Delete user: new `DELETE /api/delete-user/<user_id>/` (no PF). Old route with PF still exists but use the new one.
- Template URL names unchanged (`pending_claims_page`, `motor_claims_page`, etc.). New name: `password_change_done` (GET success page).

## Error format (all JSON APIs)
- Simple errors: `{"error": "human readable message"}` with status 400/403/404/409/429/500.
- Validation errors (DRF): `{"field_name": ["msg", ...], "motor_details": {"registration_number": ["msg"]}, "non_field_errors": ["msg"]}`.
- An unexpected server error or proxy error can still be an HTML page: never assume `response.json()` works — wrap it in try/catch and fall back to a generic message. Never show raw `responseText` to users and never `console.log` claim data or payloads.
- Write a small helper in each JS file (or a shared one in master_template.js, which loads on all claim pages) that flattens any of the shapes above into a list of plain-text lines (`"Registration number: This field is required."`). Display it with SweetAlert's `text` (not `html`), or build DOM nodes with `textContent`.

## Claim detail endpoints (category pages)
`GET /Home/api/motor-claim-details-one/<id>/` returns:
```
{ "id", "category", "name_of_insured", "intimation_date", "date_of_loss", "documented" (bool),
  "date_fully_documented", "underwriter", "branch", "handler", "status", "sub_status",
  "circumstance", "notes", "sum_insured", "dv_amount", "date_dv_issued", "date_dv_returned",
  "closure_date", "amount_paid", "tat_cl", "tat_dv", "days_pending",
  "last_updated_at" (ISO 8601 in Nairobi local time, e.g. "2026-11-30T10:15:02.123456+03:00"),
  // motor only:
  "registration_number", "motor_class", "assessor",
  // non-motor only:
  "cover_type",
  // credit life only:
  "claim_trigger" }
```
Dates are `"YYYY-MM-DD"` or `""`. Money fields are strings like `"1500.00"` or `""` when null. `days_pending` is an integer (0 is valid!) or null.
So DV fields, amount_paid, claim_trigger, cover_type should all be filled from this details response (fixes M23).

## PATCH `/Home/api/update-claim/<id>/`
- Category is taken from the stored claim. The client MAY still send `"category"` but it must equal the stored one, otherwise 400. Keep sending it, it's harmless.
- `category`, `tat_cl`, `tat_dv`, `id`, `created_at`, `updated_at` are read-only now.
- Clearing a date: send `null` (the server also accepts `""` and treats it as null). Clearing money fields: send `null` or `"0.00"`.
- Optimistic concurrency: send `"expected_updated_at": <the last_updated_at string you received from the details endpoint>`. If someone else saved in between, server returns 409 `{"error": "This claim was changed by another user..."}`. Show it and reload the details.
- Cross-field validation errors come back as `non_field_errors` or per-field errors (e.g. closure date before intimation date; status Closed without closure_date; dates in the future).
- Success returns 200 with the serialized claim.

## POST `/Home/api/add-new-claim/` unchanged (201 on success, validation errors as above).

## List endpoints (DataTables server-side)
- `days_pending` is now `0` for a claim lodged today (not `""`/null). Render 0 as 0. null means closed.
- `length=-1` ("All") is supported up to 1000 rows.
- Category values: `Motor`, `Non_Motor`, `Credit_Life`, and the filter option `Legal` may appear → map to "Legal" (fixes M27); unknown values should render as the raw text.

## Report detail endpoints
- Return 404 `{"error": "..."}` if the claim doesn't exist, isn't in that category, or no longer matches the status (pending/closed). The frontend must close the loading modal on ANY outcome (success, error, network failure) — use `complete`/`finally`.
- `days_pending` returns `0` correctly; closed claims still return `"__Closed__"`.

## User management APIs
- `GET /api/fetch-all-users/` unchanged shape: `{"data": [{user_id, name, pf, username, email, role, date_joined, last_login}], "count_info": {...}}`. `pf` and `role` can be null for superusers created on the command line; show "-".
- `POST /api/create-user/`, `PATCH /api/update-user/<id>/` errors use DRF format; `password` errors come from Django's password validators (e.g. `{"password": ["This password is too short..."]}`); `email`/`pf` uniqueness errors as field errors (`more_user_details: {pf: [...]}`).
- `DELETE /api/delete-user/<id>/` → 200 `{"success": "..."}`; 400 `{"error"}` when deleting yourself or the last admin; 404 if not found.
- On error, do NOT wipe the add-user form; only reset it on success.

## Forgot password (`/recover-password/` POST JSON `{"email"}`, `/api/confirm-otp/` POST JSON `{"email", "verification_code"}`)
- Send code: always 200 `{"success": "If an account exists for that email, a verification code has been sent."}` (no email enumeration). 429 `{"error"}` when rate-limited. 400 `{"error"}` for a missing/invalid email.
- Confirm: 200 `{"success": "..."}`; 400 `{"error": "The code is invalid or has expired..."}`; 429 `{"error"}` after too many attempts. Send `verification_code` as a string.
- "Resend code" should POST `/recover-password/` again with the same email (don't reload the page). Don't clear the email field on failure.

## Password change pages (Post/Redirect/Get)
- `/change-password/` and `/first-time-password-change/` both POST `old_password`, `new_password`, `confirm_password` (the first-time page's `old_password` is the temporary password).
- On success the server redirects to `GET /password-changed/` (renders successful_password_change.html).
- On wrong current password it redirects to `GET /change-password/incorrect/` (renders incorrect_current_password.html) for the normal change page; for the first-time page it redirects back to the form with a message.
- On validation failure (mismatch, too short, too common, all numeric, similar to username) it redirects back to the same form and adds Django `messages` (level error). The form templates must render `{% if messages %}<ul class="form-errors" role="alert">{% for m in messages %}<li>{{ m }}</li>{% endfor %}</ul>{% endif %}` near the form (add minimal CSS).
- Login: Admins are redirected (GET) to `/admin-directory-page/`, which now requires login + Admin role and gets context `role`, `name_initials`, `pf` from the server. `?next=` is honoured. Login page form unchanged. Users who must change their password are forced to `/first-time-password-change/` by middleware until they do.

## Error pages
- 400/403/404/500 templates get context-free rendering. Use `{% url 'pending_claims_page' %}` for "Go to home" (it is safe to use `{% url %}` in these templates); 500.html is rendered WITHOUT context processors, so in 500.html hard-code `href="/"`.
