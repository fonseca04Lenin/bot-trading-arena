-- One-off cleanup for a database that is already full. Same windows as scorer.RETENTION.
-- 1) Stop the ingest, strategies and scorer services first (VACUUM FULL locks the table).
-- 2) Run this file. DELETE alone does not return disk space to Neon; VACUUM FULL does, by rewriting the table.
DELETE FROM bars WHERE timeframe = '1Min' AND ts < now() - interval '2 days';
DELETE FROM bars WHERE timeframe = '5Min' AND ts < now() - interval '120 days';
DELETE FROM heartbeat_log WHERE ts < now() - interval '31 days';
VACUUM (FULL, ANALYZE) bars;
VACUUM (FULL, ANALYZE) heartbeat_log;
VACUUM (FULL, ANALYZE) equity_snapshots;
-- 3) Start the services again.
