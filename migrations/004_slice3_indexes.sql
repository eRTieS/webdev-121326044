-- Migration 004: Index for room overlap queries
CREATE INDEX IF NOT EXISTS idx_events_room_overlap ON events(room_id, start_time);
