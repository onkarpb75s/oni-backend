# ONI Python Automation — staged migration

This package adds a Python scheduler and YouTube publishing worker alongside
the existing FastAPI/LangGraph backend. It does **not** remove n8n or alter the
production Vercel deployment.

## Important deployment note

The scheduler is a long-running process. Do not start it inside a Vercel
serverless function. Deploy the API and the scheduler/worker as separate
services on a host that supports persistent processes, or run the worker
locally for initial tests.

## 1. Install dependencies

```bash
pip install -r requirements.txt
```

## 2. Database migration

Back up Neon first, then run:

```bash
psql "$DATABASE_URL" -f migrations/001_python_publishing_automation.sql
```

This migration only adds columns and an index. It does not delete existing data.

## 3. YouTube OAuth configuration

Set these environment variables in the persistent worker environment:

```env
YOUTUBE_CLIENT_ID=
YOUTUBE_CLIENT_SECRET=
YOUTUBE_REFRESH_TOKEN=
YOUTUBE_TOKEN_URI=https://oauth2.googleapis.com/token
ONI_YOUTUBE_PRIVACY_STATUS=private
ONI_YOUTUBE_CATEGORY_ID=28
ONI_YOUTUBE_DEFAULT_DESCRIPTION=Created with ONI AI Video Factory.
```

The refresh token is not the same as the n8n credential name or the OAuth
client secret. It must be obtained through the same custom Google OAuth client
with the `https://www.googleapis.com/auth/youtube.upload` scope. Never commit
these values or send them in chat.

## 4. Run scheduler in test environment only

```bash
python -m oni.automation.run_scheduler
```

The scheduler polls Neon every 30 seconds by default. Configure:
`ONI_SCHEDULER_INTERVAL_SECONDS=30` and
`ONI_SCHEDULER_BATCH_SIZE=5`.

## 5. Safe rollout

1. Keep the existing n8n workflows active as backup.
2. Use a test schedule with a private YouTube upload.
3. Confirm the new worker writes `published`, `published_at` and
   `youtube_video_id` in Neon.
4. Test failure handling and duplicate prevention.
5. Only then route new schedules to the Python scheduler.
6. Retire n8n only after end-to-end tests pass.

## Current limitations requiring follow-up before production

- The current worker records a failed schedule as `failed`; an operator must
  reset it to `scheduled` for a retry. Automated bounded retry policy is not
  yet enabled.
- Add a dedicated database idempotency constraint/claim token and reconcile
  uncertain upload outcomes before production. YouTube upload requests can
  succeed even if a network response is lost.
- Existing `generated_videos` schema is assumed to contain `blob_url` and
  `title` is optional; the worker reads `title` from the row. If the deployed
  table has no `title` column, update `_load_job` to use a constant title or
  add that column after checking the actual schema.
- The current scheduling agent rejects past scheduled times, so test schedules
  must be created in the future.
- This is a staged migration package, not a claim that the complete ONI
  generation pipeline has already been migrated or production-verified.
