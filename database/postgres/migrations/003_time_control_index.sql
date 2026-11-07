BEGIN;
SET LOCAL search_path = public, pg_catalog;

-- Replace the single column time control index with a partial covering index.
-- Equality on time_control_id, then played_at for range and order, then game_id for stable paging.
-- The ready predicate matches application searches and allows index only scans.
-- result is included so per time control result counts avoid table reads.
-- Benchmark evidence: database/benchmarks/index-benchmark-log.md
-- For a large populated database, build with CREATE INDEX CONCURRENTLY outside a transaction instead.
CREATE INDEX games_time_control_ready
    ON games (time_control_id, played_at, game_id)
    INCLUDE (result)
    WHERE import_state = 'ready';

DROP INDEX games_time_control_lookup;

COMMIT;
