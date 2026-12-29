-- Run only after backing up Neon. Adds fields used by the Python YouTube worker.
ALTER TABLE publishing_schedule
    ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS error_message TEXT,
    ADD COLUMN IF NOT EXISTS youtube_video_id TEXT,
    ADD COLUMN IF NOT EXISTS attempt_count INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_publishing_schedule_due_youtube
    ON publishing_schedule (scheduled_at)
    WHERE status = 'scheduled' AND platform = 'youtube';
