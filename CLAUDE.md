# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Life OS: a Django 5.2 (Python 3.13) personal-life web app for students (finance, tasks/habits, grades, library, social network, professional English/TOEIC). It uses server-rendered templates with Bootstrap 5 and Chart.js, and ships as a PWA. Production runs on Render (free plan, `render.yaml`, `build.sh`) with Neon Postgres; see `DEPLOY.md`. The UI text, comments, docstrings and commit messages are all in **Vietnamese**, so write new ones in Vietnamese too. Commits use the `feat: …` / `fix(social): …` style.

**Keep this file current:** with every change, check whether it makes anything here wrong or adds a command, app, cross-cutting pattern, environment rule or gotcha worth knowing. If so, update this file in the same commit. Skip details that are easy to read from the code.

## Commands

```bash
pip install -r requirements.txt            # CI also installs: ruff tblib "moto[s3]"
python manage.py runserver
python manage.py test --parallel auto      # full suite (800+ tests); always uses a throwaway DB
python manage.py test finance              # one app
python manage.py test core.test_ownership  # one module
python manage.py test finance.tests.SomeTestCase.test_method   # one test
ruff check .                               # lint: only E9 + pyflakes (F), line length 120
python manage.py makemigrations --check --dry-run   # CI fails on missing migrations
python english/validate.py                 # validate professional-English JSON content
python toeic/validate.py                   # validate TOEIC JSON content
python manage.py seed_data                 # dev sample user student / admin123
```

CI (`.github/workflows/ci.yml`) runs lint, the migration check and tests on SQLite, then runs the tests again on Postgres 17. To test against Postgres locally, set `TEST_DATABASE_URL` (and `DJANGO_DB_SSL=False`).

**Database safety:** the local `.env` may set `DATABASE_URL` to the real production database. `manage.py test` ignores it, because settings switch to `TEST_DATABASE_URL` or SQLite when `TESTING` is set. But `migrate`, `runserver` and `shell` **use the real database**. For manual runs, set `DATABASE_URL=sqlite:///<scratch path>` and `DJANGO_DB_SSL=false` first.

## Architecture

Apps: `core` (accounts, profile/XP, dashboard, calendar, backup/restore, PDF/Excel reports, push, file storage, AI), `finance` (also holds the health/body features), `productivity`, `academic`, `library`, `automation`, `english`, `toeic`, `social`. Each app has the usual Django files plus `services.py` for shared business logic. Larger apps split services into topic modules (`academic/services_*.py`, `social/posts.py`, `social/privacy.py`, `productivity/focus.py`, …).

Cross-cutting patterns that span several files:

- **Per-user data isolation.** Every user-owned model has a `user` FK, directly or through a parent such as `Task.goal.user`. Views fetch with `get_object_or_404(Model, pk=pk, user=request.user)`. `core/test_ownership.py` walks **every URL with a `<pk>`** in the urlconf and checks that another user gets no access. When you add a model with pk routes, add a sample object to `make_objects()` there.
- **Backup/restore registry.** `core/exports.py:USER_OWNED_MODELS` decides what goes into the JSON backup. `core/restore.py:RESTORE_ORDER` sets the order of FK-safe re-creation. New user-owned models must be added to both, and no test enforces this. If the model has a per-user unique constraint, also add its natural key to `MERGE_BY` in `core/restore.py`, so a "merge" restore reuses the existing row. Currently not in the backup: all `social` models, `WeeklyAISummary`, `PushSubscription`, `ReminderLog`, `DailyQuest`, `Dismissal` and `RuleRun`. Restore uses `bulk_create`, so signals (XP, automation) intentionally do not fire.
- **XP / gamification.** XP is granted with `UserProfile.award_xp_once(key, amount)` (`core/models.py`). `XPEvent` has a unique `(user, key)`, with keys like `task:12`, so awards are idempotent. Never call `add_xp` directly for a repeatable action. Badges are in `core/achievements.py` and the skill tree is in `core/skills.py`.
- **Undo delete** (`core/undo.py`): `delete_with_undo()` keeps the last deleted `Transaction`/`Task` in the session for 10 minutes and sends a message tagged `undo`, which `base.html` and `app.js` show with an undo button (`/undo/`). It restores the same pk without signals. Receipt images are not restored, so those deletes still ask first. Pass `undoable=True` to `edit_page()` to drop the confirm dialog.
- **Automation event hub.** App `signals.py` files react to saves. `automation/signals.py` turns model saves into named events through `automation/events.emit(user, event, key, ...)`. `emit` then auto-ticks habits and runs the user's "if…then" rules (`automation/engine.py`). Use `events.muted()` around code that creates data on its own, so it does not set off chain reactions. `bulk_create` imports never trigger events.
- **File storage** is switched by `DJANGO_FILE_STORAGE`: `filesystem`, `db` (`core/storage.DatabaseStorage`, a `StoredFile` model) or `s3` (`core/object_storage.py`). In `db`/`s3` mode, media is served through permission-checked views in `core/views_deploy.py` (see the tail of `config/urls.py`). Private files such as receipts live under `PRIVATE_MEDIA_ROOT` and are only served by views that check ownership. Tests always use `filesystem`, and S3 tests use `moto`.
- **AI** (`core/ai.py`): Claude reads receipts and writes the weekly review. It only runs when `ANTHROPIC_API_KEY` is set (`settings.AI_ENABLED`, always False in tests) and only when the user clicks. There is a per-user daily limit, and every failure becomes `AIError` with a Vietnamese message.
- **Cron:** there is no worker. GitHub Actions (`cron.yml`) POSTs every hour from 7:00 to 23:00 Vietnam time to `/cron/<DJANGO_CRON_SECRET>/` (`core/views_deploy.cron_run`), which charges due subscriptions and sends push reminders. `SubscriptionCheckMiddleware` can also charge on request.
- **Social privacy:** profile sections and posts each have a visibility level (`me` / `friends` / `public`), defined in `social/privacy.py`. Private-module data (money, notes, tasks) must never show up on social pages. `social/middleware.SocialGuardMiddleware` caps request body size and blocks writes from temporarily locked accounts. Rate limits are in `social/limits.py`.
- **Content-as-data:** English and TOEIC lessons, vocabulary and questions are JSON files under `english/content/` and `toeic/content/`. The database stores only learner progress. Format rules (Vietnamese explanations, 0-based `answer`, `explain` must not mention option letters, never rename a published word `w`) are in each `content/README.md`.
- **TOEIC mixed tests:** `mix-<seed>` alone is reproducible, but once the learner has history `test_mix` picks unseen groups first, so the group list travels in `?refs=` on the exam URL (and in the submit URL) and is checked by `content.mixed_from_refs()`. Results store `met` (questions seen before) and `unsure` (flagged) in `PracticeAttempt.detail`.
- **English courses (majors):** each folder `english/content/<id>/` with a `course.json` is one major; adding one needs no code. `order` sets the list position. `services.current_overview()` picks the most recently studied unfinished major for the flight path and the Today card.
- **English review across sources:** `english/review.py` mixes ESP terms (`TermProgress`), TOEIC words (`WordProgress`) and user-added `CustomWord`s (quiz id `my:<pk>`) in one Leitner quiz and routes each answer back to its own module. `due_counts()` / `today_summary()` there feed the morning digest, the Today card and daily quests. Any English study calls `automation.events.english_studied()` (keyed per day), which drives the `english` habit source and the `english_study` rule trigger.
- **Study sessions:** `toeic.js` `initCards` / `initQuiz` run flashcards and word review for ESP, TOEIC and mixed review alike. A stage with `data-focus` hides the app shell through CSS `:has`, so only set it when there is something to study. The mock exam sets it from `initTest` when the learner presses start, and after submitting, `?done=1` plays the `.tq-dawn` sky once on the result page. A word is graded on its first answer; wrong words are asked again without changing the grade. Leaving midway saves what was done (`saveOnLeave`). Every review POST answers with `toeic.services.review_response()`, which grants XP once per day.
- **Flight path:** the lesson route on the English home page comes from `english/views._flight_path()` (5 stops per row, must match the `.fp-stops` grid in `main.css`).
- **Recorded audio:** `python manage.py toeic_audio` (needs `edge-tts` and network) generates hashed MP3s into `static/toeic/audio/` for TOEIC listening/dictation and ESP terms, examples and readings. `toeic.js` plays a clip when `src` is set and a `[data-audio]` element gives the folder; otherwise it falls back to browser speech. `--prune` deletes clips no longer referenced, so new clip kinds must be added to `wanted()`.
- **Shared edit page:** `core/editing.edit_page()` together with `templates/form_page.html` is the generic edit/delete view. Use it for new edit pages (`library`, `social` and `toeic` do not use it).

## Frontend gotchas

- `templates/base.html` loads static assets with a manual cache-busting query (`main.css?v=N`, `app.js?v=N`, …). Bump the version when you change those files.
- `templates/sw.js` is a template-rendered service worker. It keeps two caches: static, and per-user `PAGES`, which is cleared on logout. Bump the cache names (`lifeos-*-vN`) when the caching logic changes.
- **Colours** ("Bầu trời" theme, light by default): everything derives from tokens at the top of `main.css`. `--field` (#B9E3F8, changed by the theme) is for large areas and always takes `--field-ink` text, never white. Use `--btn-bg`/`--btn-ink` for primary fills, `--accent-light` for accent text (readable in both themes), `--track` for empty progress bars, `--tint-sky/cream/pink/mint/lavender` for small pastel fills (they adapt to dark mode), and `--sun` only for XP/rewards. The home greeting and guest pages share `templates/partials/sky_scene.html`.
- **Themes** (`core/themes.py`): six themes, saved in `UserProfile.theme` / `dark_mode` through `/me/theme/`; colours are `[data-accent="<code>"]` blocks in `main.css`. The server prints `data-user-theme` / `data-user-dark` on `<html>`, and the head script copies them to localStorage so guest pages match. `night` also switches to dark mode.
- **Daily gift** (`core/gifts.py`): opens only after real XP was earned today, so a gift never creates a streak day. `DailyGift` is unique per user and day. Every third streak day adds a sticker from `room.GIFT_STICKERS`, which unlocks that character in the room.
- **Sounds** (`static/js/sound.js`): synthesised with Web Audio, off by default, remembered per device. It listens to the same `lifeos:*` events as the companion, plus `lifeos:done`.
- **Companion** (`templates/partials/companion.html`, `static/js/companion.js`): the sticker in the corner. It only listens to document events: `lifeos:xp`, `lifeos:level`, `lifeos:badge`, `lifeos:gift`, `lifeos:page` (from `fx.js`) `lifeos:toast` and `lifeos:theme` (from `app.js`). Moods, lines and priorities are in `MOODS`; a mood's `face` is a `data-*` image on the partial. It hides on `[data-focus]` and chat pages.
- **Celebrations** (`fx.js`): `LifeFX.levelUp()` and `LifeFX.badge()` queue one card at a time. A Django message with `extra_tags='badge <tier> <icon>'` becomes an unlock card instead of a toast. A form with `data-done-form` plays the tick effect and then submits normally, so the server still decides XP.
- **Activity streak** (`core/profile.streak_summary` / `streak_month`): a day counts only if it has an `XPEvent` with a positive amount. It is separate from habit streaks (`UserProfile.longest_streak`).
- **Personal room** (`core/room.py`, `/me/room/`): the item catalogue and unlock rules (level, badge count, best activity streak) live in code; `RoomLayout.items` stores only `{slot: item code}`. Never rename a published code. Furniture is original SVG in `core/partials/room_art.html` (symbol `ra-<art>`, coloured by `--c1/--c2/--c3`), so a recolour needs only a new `Item`.
- **Which sticker goes where**: `core/friends.py` maps empty states (by icon) and the home greeting (by time of day, one per day) to different stickers; section pages show one beside the title with `.page-friend`. Avoid reusing one image across sections. Character stickers stay still; motion belongs to the scenery and UI around them.
- **Ambient particles** (`partials/ambient.html`): drift behind the content, shape set per theme in `main.css`, hidden on `[data-focus]` and chat pages, only on the home page and the room, switched off per device by `#ambientToggle`.
- **Count-up** (`fx.js`) is opt-in through `data-count-up`. Never use it for money or grades: a number that is still counting is a wrong number.
- **Phone layout**: `.tx-table` rows become cards, and the transaction form is an `offcanvas-lg` sheet (`#txForm` in the URL opens it). Add `data-scroll-end` to a sideways-scrolling history so it opens at today. `[data-swipe]` rows on the home page only click the buttons already in the row.
- **Page scripts go in `extra_js`**: `nav.js` swaps `<main>` without running scripts inside `content`.
- Sticker images in `static/stickers/ban/` are supplied by the user and shown as they are; do not redraw them. The untracked `static/stickers/nhan-vat/` holds the raw originals.
- A strict CSP is enforced (`core/middleware.ContentSecurityPolicyMiddleware`). If you add a new CDN or external origin, add it to `CONTENT_SECURITY_POLICY` in `config/settings.py`, or it gets blocked.
- Settings that change by environment are all env-driven through `.env` (see `.env.example` for every variable).
