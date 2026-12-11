# EBIL Claims Portal: Proposed Changes

Date: 2026-11-30. These are proposals only; none of them has been made yet. They build on the fixes recorded in `solved.md`.

**Goal:** a portal that is robust and strict about its data, fast with no long reloads, lightweight, and looks professional and corporate, with one consistent colour palette and subtle animations.

---

## 1. Where the app stands today

All figures below were measured in the repository.

**Duplication**

| Area | Today | Why it matters |
|---|---|---|
| Category pages (Motor, Non-Motor, Credit Life) | Three near-copies of everything:<ul><li>templates of 1,150–1,580 lines each;</li><li>JS of about 51 KB each;</li><li>CSS of about 35 KB each.</li></ul> | Every fix has to be made three times, and the copies drift apart. That drift caused bug C5 (`showSwal` missing on one page). |
| Filter options (handlers, branches, underwriters) | Hard-coded in the HTML, about 400 `<option>` tags in the Motor template alone. | A new handler means editing several templates. The database accepts any free-text value. |
| Status and sub-status | Free text in the database. The allowed values live only in JS (`subStatusOptions`). | A typo such as "paid" instead of "Paid" silently breaks the reports. |

**Look and feel**

| Area | Today | Why it matters |
|---|---|---|
| Colours | 194 distinct hex colours, including about 10 shades of gold. Only a few files use CSS variables. | The look is inconsistent and hard to theme. |
| Fonts | Three Google Font families (Inter, Libre Baskerville + Source Sans 3, IBM Plex Mono) plus system fonts. | A render-blocking third-party request on every page and a mixed visual identity. Each page load also contacts Google. |
| Icons | Emoji in the navigation (🏠 📊 ⚙). | Emoji render differently on each OS and look informal. |
| Page structure | The 8 account pages (login, password pages, user management…) don't extend a base template, and each repeats its own `<head>`, header and footer. Two templates embed `<style>` blocks. | The same chrome is duplicated with small differences. |

**Speed and weight**

| Area | Today | Why it matters |
|---|---|---|
| Navigation | Every click (category card, nav link) reloads the whole page and re-initialises DataTables. | The page flashes white and the table re-fetches. It feels slow even when the server is fast. |
| JS on a category page | jQuery 87 KB + DataTables 91 KB + SweetAlert2 79 KB (+30 KB CSS) + page script 51 KB + master 9 KB ≈ **320 KB of JS and about 100 KB of CSS** before compression. | Heavy for an internal CRUD app, especially on a branch office connection. |
| Chart.js | 208 KB. Loaded synchronously on the report pages. | It blocks rendering. |
| Report pages | Every visit recomputes all-time aggregates over the whole `Claim` table. | Gets slower as data grows. |

---

## 2. Guiding principles

1. **Keep the server rendering the pages.** Do not rewrite the app as a React or Vue single-page app. Django templates + a small library (htmx, 14 KB) for partial page updates give "no reload" speed with less code and fewer failure modes. You also don't need a separate API layer, build pipeline or second app to deploy.
2. **One source of truth for every rule.**
   - Allowed values (status, sub-status, categories, branches) live in the database.
   - The server renders them into forms and validates them.
   - JS never holds its own copy.
3. **One design system.** Every colour, space, radius, shadow and duration comes from CSS custom properties (design tokens). No raw hex values in component CSS.
4. **Performance budget**, enforced in CI:
   - ≤ 60 KB of JS and ≤ 40 KB of CSS (gzip) on a typical page;
   - first contentful paint < 1 s;
   - page-to-page navigation < 200 ms.
5. **Progressive enhancement.** Every page still works if a script fails to load, because links and forms fall back to normal requests.

---

## 3. Design system

### 3.1 Colour palette (corporate navy + gold)

The gold is kept as the brand accent. A deep navy (already used for the Excel export headers, `#0F1F38`) becomes the primary colour. I checked contrast against WCAG AA.

| Token | Hex | Use | Contrast |
|---|---|---|---|
| `--brand-navy-900` | `#0F1F38` | Top bar, sidebar, primary buttons | 16.5:1 on white |
| `--brand-navy-700` | `#1E3A5F` | Hover on navy surfaces | |
| `--brand-navy-50` | `#EEF2F8` | Selected row, active nav background | |
| `--brand-gold-500` | `#C9A227` | **Accent only**: active indicators, focus rings, icons and fills. Never body text on white (2.4:1 fails). | 6.8:1 on navy |
| `--brand-gold-700` | `#8A6D12` | Gold text or links on white | 4.9:1 ✔ |
| `--brand-gold-50` | `#FBF6E6` | Highlight backgrounds | |
| `--neutral-900` | `#1E293B` | Body text | 14:1 |
| `--neutral-600` | `#475569` | Secondary text | 7.6:1 |
| `--neutral-500` | `#64748B` | Placeholder or meta text | 4.8:1 |
| `--neutral-200` | `#E2E8F0` | Borders, dividers | |
| `--neutral-50` | `#F8FAFC` | Page background | |
| `--surface` | `#FFFFFF` | Cards, tables, dialogs | |
| `--success-700` / `--success-50` | `#15803D` / `#F0FDF4` | Paid, saved | 5.0:1 |
| `--warning-700` / `--warning-50` | `#B45309` / `#FFFBEB` | 10–15 days pending | 5.0:1 |
| `--danger-700` / `--danger-50` | `#B91C1C` / `#FEF2F2` | > 15 days, rejected, errors | 6.5:1 |
| `--info-700` / `--info-50` | `#1D4ED8` / `#EFF6FF` | Info toasts, links | 6.7:1 |

- **Categories:** each category gets one fixed colour, used for its card, badge and chart series, for example Motor = navy, Non-Motor = teal `#0F766E`, Credit Life = plum `#7E22CE`, Legal = slate `#475569`.
- **Charts:** use the same tokens so they match the UI.
- **Dark mode:** optional later. Tokens make it a single `[data-theme="dark"]` block.

### 3.2 Typography

- **One family:** *Inter* (variable font), **self-hosted** as a single WOFF2 (~100 KB, cached forever).
  - No more Google Fonts request, and no third-party privacy leak.
  - `font-display: swap`, with a preload of the one file.
- **Numbers:** `font-variant-numeric: tabular-nums` on every figure (amounts, days, counts) so columns line up.
- **Type scale (rem):** 0.75 / 0.875 (table body) / 1 (body) / 1.125 / 1.25 / 1.5 / 2 (page titles).
- **Weights:** 400 for body, 500 for labels, 600 for headings, 700 for KPI numbers.
- **Remove:** Libre Baskerville and Source Sans 3 (the serif looks dated next to a data-heavy UI). IBM Plex Mono is used only for claim IDs, so `ui-monospace` is enough.

### 3.3 Spacing, radius, elevation

- **Spacing:** a 4 px scale: `--space-1` = 4 px … `--space-8` = 32 px, `--space-12` = 48 px.
- **Radius:** `--radius-sm` 6 px for inputs and badges, `--radius-md` 10 px for cards and dialogs, `--radius-full` for pills and the avatar.
- **Elevation:** three shadows only:
  - `--shadow-1` for cards;
  - `--shadow-2` for dropdowns and popovers;
  - `--shadow-3` for dialogs.

  Use subtle, cool-tinted navy shadows, not pure black.

### 3.4 Motion (animations)

Animations should be quick and purposeful, never decorative loops.

| Token | Value | Use |
|---|---|---|
| `--dur-fast` | 120 ms | Hover and focus colour changes, button press |
| `--dur-base` | 200 ms | Dropdowns, toasts, tab underline, row highlight |
| `--dur-slow` | 300 ms | Dialog open/close, side drawer slide, page content cross-fade |
| `--ease-out` | `cubic-bezier(.2,.8,.2,1)` | Things entering |
| `--ease-in` | `cubic-bezier(.4,0,1,1)` | Things leaving |

- **Page transitions:** the **View Transitions API**. Old content fades out and the new content fades in, with no white flash. It is free on Chromium and Edge, the corporate standard, and falls back to an instant swap elsewhere.
- **Dialogs:** native `<dialog>` with a fade-and-scale entry (0.98 → 1) and a fading backdrop blur.
- **Data loading:** skeleton rows (shimmering placeholder bars) instead of a full-screen spinner. The table keeps its height, so nothing jumps.
- **KPI counters:** animate from 0 to the value once, in 600 ms, when the card first appears.
- **Saved-field feedback:** a brief green tick and a 1 s background pulse on the edited row after an update.
- **Accessibility:** wrap every animation in `@media (prefers-reduced-motion: no-preference)`, so it is disabled for users who ask for reduced motion.
- **Performance:** animate only `opacity` and `transform`, which the GPU handles. Never animate `width`, `height` or `top`.

### 3.5 Components (one shared, documented set)

Build these once in `static/core/components.css`, with one Django template partial each under `templates/components/`.

- **Inputs:**
  - Buttons: primary (navy), secondary (outline), ghost, danger, icon-only. Each has a loading state with an inline spinner, and is disabled while a request is in flight.
  - Form fields: label, input, hint text and error text stacked consistently. Errors show inline under each field, not in a popup.
  - Searchable select: for long lists such as handlers and branches. Use native `<select>` plus a datalist, or a small 5 KB combobox, not a large library.
- **Display:**
  - Badges:
    - status: Pending = warning, Closed = neutral;
    - sub-status: Paid = success, Rejected = danger;
    - category: each category's own colour.
  - Days-pending pill: ≤ 10 days green, 11–15 amber, > 15 red. The same rule everywhere, defined once.
  - KPI card: icon, label, big number, and the change versus last month (▲▼).
  - Data table: sticky header, zebra rows, row hover and a clickable row cursor. Compact and comfortable density toggle, and an empty state with an illustration and an explanation.
- **Feedback:**
  - Toasts: top-right, auto-dismiss after 4 s, and they stack. They replace SweetAlert2 for success and info messages.
  - Confirm dialog: a native `<dialog>` that replaces SweetAlert2's confirm for destructive actions.
- **Navigation and layout:**
  - Side drawer: the claim edit form slides in from the right. You keep the table visible for context instead of a centred modal.
  - Breadcrumbs and page header: title, subtitle, and primary actions aligned to the right.
- **Icons:** one inline **SVG sprite** (Lucide or Heroicons outline set, about 30 icons, ~6 KB) replaces all emoji.

---

## 4. Layout proposals

### 4.1 App shell (all signed-in pages)

```
┌───────────────────────────────────────────────────────────────────────┐
│ ▣ Novact Claims        🔍 Search claims, reg. no…   (?)   🔔   [AB ▾] │  ← 56px navy top bar
├──────────────┬────────────────────────────────────────────────────────┤
│ ▸ Dashboard  │  Claims › Motor                         [+ New claim]  │
│ ▾ Claims     │  ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐                   │
│    All       │  │ 4802 │ │ 2156 │ │ 1568 │ │ 1078 │  KPI / category   │
│    Motor     │  └──────┘ └──────┘ └──────┘ └──────┘  cards (clickable)│
│    Non-Motor │  [Handler ▾] [Branch ▾] [Sub-status ▾]  [Clear] [⤓ XLSX]│
│    Credit L. │  ┌───────────────────────────────────────────────────┐ │
│    Legal     │  │ table…                                             │ │
│ ▸ Reports    │  └───────────────────────────────────────────────────┘ │
│ ▸ Users (adm)│                                                        │
│ ─────────    │                                                        │
│ Settings     │                                                        │
└──────────────┴────────────────────────────────────────────────────────┘
```

- **Persistent left sidebar** (collapsible to icons, remembered in `localStorage`) instead of the top nav plus category cards. Every section is one click away, and the active item is always visible.
- **Global search** in the top bar, shortcut `/`. It searches by insured name, registration number or claim ID across all categories, and results appear in a dropdown as you type (debounced and server-side). This replaces each page's own search box for "find a claim" tasks. Table search stays for filtering.
- **The sidebar is rendered once.** Only the main content area swaps when you navigate (§5.1). That removes most of the "page reload" feeling.
- **Account menu** (avatar ▾): profile, change password, admin directory (admins), sign out.
- **Responsive:** below 1024 px the sidebar becomes a slide-over drawer and the tables scroll horizontally with the first column frozen.

### 4.2 Claims list pages (All, Motor, Non-Motor, Credit Life, Legal)

- **One template and one JS module** for all categories, driven by a per-category configuration: columns, detail fields and labels. That removes about 2,700 lines of duplicated HTML, about 100 KB of duplicated JS and about 70 KB of duplicated CSS.
- **Filters:**
  - shown as a chip bar with a "Clear all" button;
  - stored in the URL query string (`?handler=…&branch=…`), so a filtered view can be bookmarked or shared and survives a refresh;
  - the export button uses the same filters, so "what I see is what I download".
- **Saved views** (optional): "My pending claims", "> 15 days", "Pending with client". Each is one click and stored per user.
- **Columns:** a column chooser (show or hide, remembered per user), right-aligned numeric columns and a sticky first column (insured name).
- **Row actions:** clicking a row opens the side drawer, and a kebab menu (⋮) offers "Copy claim ID", "Open in new tab" and "View history".
- **Bulk actions** (admins): select rows, then "Assign handler", "Change sub-status" or "Export selected".

### 4.3 Claim detail and edit (side drawer)

- **Header:** claim ID, insured name, category badge, status badge and the days-pending pill.
- **Body:** grouped sections with clear headings: *Claim*, *Dates*, *Financials*, *Category details*, *Notes*.
- **Viewing:** opens read-only, with an "Edit" button. That prevents accidental edits, which the current always-editable form allows.
- **Editing:**
  - Changed fields get a gold left border, so it is clear what will be saved.
  - The Save button shows the number of changes ("Save 3 changes").
  - **Server validation errors appear under each field**, using the DRF errors the API already returns.
- **"Last updated by X, 2 h ago"**, using the audit log (§6.3), plus a **History tab** listing who changed what and when.
- **Edit conflicts:** if a save returns 409 (someone else saved first), show a friendly banner with a "Reload latest" button, instead of only an error popup.
- **Keyboard:**
  - `Esc` closes the drawer, with an "unsaved changes" prompt if needed;
  - `Ctrl+S` saves;
  - `J`/`K` moves to the next or previous claim without closing the drawer.

### 4.4 New-claim form

- **Category chooser first.** Picking a category reveals only that category's fields, with one shared form instead of three copies.
- **Smart defaults:**
  - today's date for intimation (local time);
  - the signed-in user as handler, where that applies;
  - the branch from the user's profile.
- **Inline validation** on blur (`required`, date order, amounts ≥ 0), mirroring the server rules. The server stays the authority.
- **After saving:**
  - a toast "Claim #4812 created", with buttons "Open" and "Add another";
  - the form stays open if "Add another" is ticked, for batch data entry.
- **Duplicate warning:** a soft "possible duplicate" warning when the same registration number, or the same insured name and loss date, already has a pending claim.

### 4.5 Dashboard (new landing page)

Replaces "All pending claims" as the home page. Open claims stay one click away in the sidebar.

- **KPI cards:**
  - Pending
  - Closed this month
  - Settlement ratio (last 90 days)
  - Average DV turnaround
  - Claims over 15 days

  Each card shows a trend arrow and links to the pre-filtered list.
- **Charts:**
  - "My work" for the signed-in handler: pending count by age bucket (0–10 / 11–15 / > 15 days);
  - a compact lodged-vs-closed line for the last 12 months.
- **Action list:** "Needs attention": the 10 oldest pending claims, and claims pending with the underwriter for more than 15 days.

### 4.6 Reports & Analysis

- **One reports page with tabs:** Underwriter performance | Claims data | Trends. Tabs swap content without a full reload (§5.1).
- **Filters on every tab:**
  - date range (this month / quarter / year / custom; defaults to this year), replacing the hard-coded year and "all time";
  - category, branch and underwriter.
- **Charts:**
  - every chart uses the palette tokens and shows exact values on hover;
  - each chart has "Download PNG" and "Download data (XLSX)" buttons;
  - each chart has a text summary for screen readers.
- **Underwriter table:** sortable, with a sparkline column showing each underwriter's monthly settlement ratio, and conditional colours from the tokens.

### 4.7 Sign-in and account pages

- **One `auth_base.html` layout** for all of them:
  - a split screen with the brand panel (navy, gold logo, tagline) on the left and the form card on the right;
  - a single centred card on mobile.
- **Login:** show/hide password, caps-lock warning, "Remember me" explained, and the rate-limit message shown inline.
- **Password pages:** a live checklist (already partly built) plus a 4-segment strength meter, and the server's messages shown inline.
- **Forgot password:** a 3-step stepper (Email → Code → Done), a 6-box OTP input with paste support and auto-advance, and a visible resend countdown (already added).
- **Error pages (400/403/404/500):** same shell, a friendly illustration, a clear next action, and a request ID shown for support (§6.6).

### 4.8 User management (admins)

- **Users table:** status chips (Active / Must change password / Never logged in) and last-login shown as relative time ("3 days ago").
- **User actions** (a side drawer, as in §4.3):
  - edit name, email, role and PF;
  - "Reset password", which generates a temporary password, emails it, and sets *must change*;
  - "Deactivate" (reversible) instead of hard delete;
  - "Delete" moves to a danger zone and needs the username typed to confirm.
- **Audit:** "Created by / on", and role changes are recorded in the audit log.

---

## 5. Speed: "lightning fast, no prolonged reloads"

### 5.1 Navigation without full reloads (biggest perceived win)

- Add **htmx** (14 KB gzip) with `hx-boost` on the sidebar, tabs and filter links.
  - Clicking a link fetches the page in the background and swaps only `<main>`. The sidebar, top bar and loaded scripts stay.
  - The URL and Back button keep working, and without JS it falls back to normal navigation.
- **Speed tricks:**
  - Wrap the swap in `document.startViewTransition()` for the cross-fade (§3.4).
  - **Prefetch on hover:** start loading a page when the pointer rests on a link for 65 ms. Navigation then often feels instant.
  - Show a **slim progress bar** at the top (2 px gold) for any request over 150 ms, instead of a blocking spinner.

### 5.2 Smaller and fewer assets

| Change | Saving |
|---|---|
| Replace **SweetAlert2** (79 KB JS + 30 KB CSS) with native `<dialog>` + a 2 KB toast helper | ≈ 109 KB |
| Remove **jQuery** gradually: DataTables 2 works without it, and the rest is about 40 small `$()` calls that become `querySelector`/`fetch` | ≈ 87 KB |
| Merge the three category JS/CSS files into one module (§4.2) | ≈ 100 KB JS + 70 KB CSS |
| Load **Chart.js** only on report pages, `defer`red, using the ESM build with only line/bar registered (tree-shaken) | ≈ 120 KB on report pages, 208 KB everywhere else |
| One self-hosted variable font instead of three Google families | 1 request and about 300 ms of render-blocking removed |
| SVG icon sprite instead of emoji or images | Consistent icons, about 6 KB |
| Minify and bundle the app JS/CSS with **esbuild** (a single binary, no Node project needed) at Docker build time | 40–60 % on app code |

**Result:** a typical signed-in page goes from about 320 KB to about 120 KB of JS (about 40 KB gzipped) and from about 100 KB to about 30 KB of CSS, and the shell is cached after the first visit.

### 5.3 Caching and delivery

- WhiteNoise already serves hashed file names. Add a long-lived `Cache-Control: max-age=31536000, immutable` for them, and brotli compression (WhiteNoise does this with the `brotli` package installed).
- **Static caching:** serve static files from a CDN or the reverse proxy (nginx or Caddy) in production. Gunicorn workers then only handle dynamic requests.
- **Preloads:** `<link rel="preload">` for the font and the app CSS. `<link rel="modulepreload">` for the page module.
- **HTTP/2 or HTTP/3** at the proxy, so many small files are cheap.

### 5.4 Server and database speed

- **Composite indexes** for the hot list queries:
  - `(status, category, intimation_date, id)`;
  - `(status, sub_status)`;
  - `(status, handler)`;
  - `(status, branch)`.

  Also partial indexes `WHERE status = 'Pending'`, since most screens only show pending claims.
- **Cheaper counts:**
  - cache the category counts for 30–60 s, or keep a tiny counters table updated on save;
  - for unfiltered DataTables totals on large tables, use Postgres's `reltuples` estimate.
- **Keyset ("seek") pagination** for deep pages instead of `OFFSET`, which slows down linearly.
- **Pre-aggregated reports:** a nightly (or on-save) **summary table** or **materialized view** by month × underwriter × category. Report pages then read about 100 rows instead of scanning every claim.
- **Faster JSON:** list endpoints return only the visible columns (already mostly true). Use `orjson` as the JSON encoder.
- **Database connections:**
  - Local Postgres: `CONN_MAX_AGE = 60` plus `CONN_HEALTH_CHECKS = True`, to avoid reconnecting on every request.
  - Supabase: keep PgBouncer.
- **Background jobs:** move email sending and large exports to a **task queue**. Options are Django 6's `django.tasks` with a database-backed worker, or RQ with Redis. A large export becomes "We're preparing your file…" and then a download link and toast. No request waits more than about 1 s.
- **Shared cache:** a **Redis** cache shared by all gunicorn workers, used for rate limits, counts, sessions (`cached_db`) and rendered report fragments.

---

## 6. Robustness and strictness

### 6.1 Strict data model

- **Reference tables instead of free text:**
  - `Branch`, `Handler` (linked to `User`), `Underwriter`, `MotorClass`, `CoverType`, `ClaimTrigger`, `Circumstance`;
  - foreign keys with `PROTECT` on delete;
  - admins manage them in the Django admin or a "Settings → Lists" screen;
  - filter dropdowns are rendered from these tables, so the 400 hard-coded `<option>` tags go away.
- **Enums** (`TextChoices`) for `status` and `sub_status`. Use the same tables for `category` too, adding "Legal" properly if it is a real category.
- **Database `CheckConstraint`s**, so even admin, shell or bulk writes can't break the rules:
  - `sub_status` is valid for its `status` (Pending → *with underwriter/client*, Closed → *Paid/Rejected*);
  - `status = 'Closed'` ⇒ `closure_date IS NOT NULL`;
  - `date_of_loss <= intimation_date`;
  - `closure_date >= intimation_date`;
  - `date_dv_returned >= date_dv_issued`;
  - every amount ≥ 0.
- **A data-cleaning migration** that maps existing free-text values onto the new reference rows and reports any value it can't map, before the constraints are switched on.
- **Generated columns:** make `tat_cl`/`tat_dv` Postgres `GeneratedField`s (Django ≥ 5), so they can never be stale, even after `bulk_update`.

### 6.2 One service layer

- Move the business logic (create claim, update claim, close claim, reassign) into `claim_handling/services.py`. Views, the admin, imports and tests all call the same functions, so rules can't be bypassed through another entry point.
- **State machine:** explicit allowed transitions (Pending → Closed, Closed → Pending only for admins, with a reason). Invalid transitions are rejected with a clear message.

### 6.3 Audit trail and recoverability

- **`ClaimHistory`** table (or `django-simple-history`): who changed which field, the old value, the new value and when. It powers the History tab (§4.3) and answers "who closed this claim?".
- **Soft delete** for claims and users (`is_active` / `deleted_at`) instead of hard deletes.
- **Backups:**
  - Supabase point-in-time recovery enabled;
  - a weekly automated restore test into a staging database.

### 6.4 Security hardening

- **Content-Security-Policy:**
  - `default-src 'self'`, with no inline scripts (move the remaining inline handlers into JS files);
  - this blocks a whole class of XSS even if an escaping bug comes back;
  - Django 6 has built-in CSP support.
- **Login security:**
  - **Two-factor login** (TOTP) for admins, using `django-otp`;
  - a 30-minute idle session timeout with a "You'll be signed out in 1 min" warning dialog.
- **Least privilege:** a read-only "Viewer" role for management. The role check runs per action (view, edit, close, export, manage users) in one permissions module.
- **Supply chain:** CI checks dependencies (`pip-audit`), and Dependabot or Renovate keeps them updated.

### 6.5 Quality gates (CI)

These run on GitHub Actions on every push.

- **Lint and type checks:**
  - `ruff` (lint and format) and `mypy` with django-stubs (already in `requirements-dev.txt`);
  - `djlint` for templates;
  - `eslint` and `stylelint` (the latter forbids raw hex colours outside the tokens file).
- **Tests:**
  - unit and API tests against **real Postgres** in a service container; this fixes the current SQLite workaround;
  - a coverage target of ≥ 85 % on `services.py` and the views;
  - **end-to-end tests with Playwright** for the key journeys: log in → filter → edit a claim → export, plus forgot password, first-login password change, and create user.
- **Performance and accessibility:**
  - **Lighthouse CI** with the performance budget (§2), so a pull request fails if a page gets heavier or slower;
  - **accessibility checks** (axe-core) in the Playwright run.
- **Database:** `manage.py makemigrations --check` and `check --deploy` must pass.

### 6.6 Observability and operations

- **Error tracking:** Sentry (free tier) for backend and frontend errors, with user ID and claim ID attached (no personal data).
- **Structured JSON logs** with a **request ID** on every log line and response header. The error pages show this ID, so support can find the exact failure.
- **Health checks:** `/healthz` (the process is alive) and `/readyz` (the database is reachable), used by Docker and the load balancer.
- **Uptime and slow requests:** uptime monitoring plus an alert on error-rate or response-time spikes. Slow-query logging (Postgres `log_min_duration_statement = 500ms`).
- **Gunicorn:** `--workers = 2×CPU+1`, `--max-requests 1000 --max-requests-jitter 100` (recycles workers that slowly leak memory), and graceful timeouts.
- **Staging:** a staging environment that mirrors production. Deploys are automatic from `main` after CI passes, and roll back with one click.

### 6.7 Frontend strictness

- **One `api.js` client** wrapping `fetch`. Every request goes through it, which gives:
  - the CSRF header;
  - a timeout (15 s) and one retry on network errors for GET requests;
  - parsing of JSON *or* HTML error bodies;
  - DRF errors turned into per-field messages;
  - a global "You've been signed out" handler on 401/403.
- **Safe defaults:**
  - all text rendered through `textContent` or an `escapeHtml` helper;
  - an ESLint rule bans `innerHTML` with variables.
- **Forms:**
  - a dirty-form guard: "You have unsaved changes" before closing a drawer or navigating away;
  - double-submit protection built into the shared button component, not repeated per page.
- **Offline:** an "Offline" banner shown via the `navigator.onLine` events. Writes are disabled until the connection returns.

---

## 7. Other user-friendliness improvements

- **Keyboard shortcuts:** `/` search, `N` new claim, `G D` dashboard, `?` shortcut help.
- **Remembered preferences** per user: table density, visible columns, page size and default filters.
- **Relative dates:** "2 days ago" with the exact date on hover. Days pending is colour-coded the same way everywhere.
- **Empty and error states** that explain what to do ("No claims match these filters. [Clear filters]").
- **Notifications** (🔔): claims assigned to me, and claims crossing 15 days pending. A daily email digest is optional.
- **Excel import** for bulk onboarding (admins): upload, then a preview with per-row validation errors, then confirm. It replaces the DEBUG-only bulk endpoint.
- **Accessibility:**
  - visible focus rings (gold, 2 px);
  - a "Skip to content" link;
  - ARIA labels on icon buttons;
  - every form error announced to screen readers;
  - target WCAG 2.2 AA.
- **Print-friendly CSS** for a claim summary sheet.

---

## 8. Suggested roadmap

Effort is rough, for one developer: **S** ≤ 2 days, **M** 3–7 days, **L** 1–3 weeks.

| Phase | Scope | Effort | Outcome |
|---|---|---|---|
| **1. Foundation** | <ul><li>Design tokens + self-hosted Inter + SVG icon sprite (§3.1–3.3).</li><li>App shell with sidebar (§4.1).</li><li>`auth_base.html` (§4.7).</li><li>Shared `api.js` + toast + `<dialog>` components; SweetAlert2 removed (§3.5, §6.7).</li></ul> | M–L | One consistent look, about 110 KB lighter, fewer duplicated templates |
| **2. Speed** | <ul><li>htmx boost + View Transitions + prefetch + progress bar (§5.1).</li><li>Composite and partial indexes, cached counts (§5.4).</li><li>Chart.js only where needed; esbuild minification (§5.2).</li></ul> | M | No full-page reloads; navigation < 200 ms |
| **3. One claims module** | <ul><li>Merge the three category pages into one template and JS module (§4.2).</li><li>Side-drawer editor with inline errors (§4.3).</li><li>New-claim form (§4.4).</li><li>Filters in the URL.</li></ul> | L | About 270 KB less duplicated code; one place to fix bugs |
| **4. Strict data** | <ul><li>Reference tables + enums + CheckConstraints + data-cleaning migration (§6.1).</li><li>Service layer + state machine (§6.2).</li><li>Audit history (§6.3).</li></ul> | L | The database itself refuses bad data; full change history |
| **5. Insight** | <ul><li>Dashboard (§4.5).</li><li>Reports with date-range filters and pre-aggregated tables (§4.6, §5.4).</li><li>Background exports (§5.4).</li></ul> | M–L | Fast reports at any data size |
| **6. Hardening** | <ul><li>CSP, 2FA for admins, idle timeout (§6.4).</li><li>CI with Postgres tests, Playwright, Lighthouse and axe (§6.5).</li><li>Sentry, health checks, Redis, staging (§6.6).</li></ul> | M–L | Regressions are caught before release; problems are seen within minutes |
| **7. Polish** | <ul><li>Keyboard shortcuts, saved views, notifications, Excel import, dark mode (§7).</li></ul> | M | Power-user productivity |

Phases 1–2 can ship in a few weeks and give most of the visible improvement. Phases 3–4 give most of the robustness.

---

## 9. How we'll know it worked

| Metric | Target |
|---|---|
| JS / CSS shipped per page (gzip) | ≤ 60 KB / ≤ 40 KB |
| First contentful paint (office network, cold cache) | < 1.0 s |
| Page-to-page navigation (warm) | < 200 ms, with no white flash |
| Claims table draw, server time p95 | < 150 ms at 100k claims |
| Report page, server time p95 | < 300 ms |
| Lighthouse Performance / Accessibility | ≥ 95 / ≥ 95 |
| Distinct colours in CSS outside the tokens file | 0 |
| Duplicated category code (templates + JS + CSS) | 0 |
| Backend test coverage of business logic | ≥ 85 %, all tests on Postgres |
| Production errors visible to users per week | → 0, tracked in Sentry |

---

## 10. Risks and decisions needed

- **Visual redesign means user retraining.** Ship the shell behind a feature flag ("Try the new look"), collect feedback from two or three handlers, then switch everyone over.
- **The data-cleaning migration (§6.1) needs a business owner** to confirm the canonical lists: branches, handlers, underwriters, sub-statuses, and whether "Legal" is a category or a sub-status.
- **Role model:** decide who may close claims, reopen claims, export data and manage reference lists, before the permission module is built (§6.4).
- **Hosting:** Redis and a task worker add two small services. If that's not possible, the database-backed cache and task options still work at the current scale.
- **Browser baseline:** confirm the organisation uses current Edge or Chrome. View Transitions and `<dialog>` are fully supported there; other browsers fall back gracefully.
