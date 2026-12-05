-- Migration 005: Slice 5 (notifications and the main page)

-- Set when a saved event's "Reservation is open" notification has been sent, so it is sent once
ALTER TABLE saved_events ADD COLUMN IF NOT EXISTS open_notified BOOLEAN NOT NULL DEFAULT FALSE;

-- When an event was published; announcements are listed newest first
ALTER TABLE events ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ;

-- People who asked to be told when a laptop frees up for an event
CREATE TABLE IF NOT EXISTS equipment_watchers (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, event_id)
);
