-- Where the database space goes. Run in the Neon SQL editor (or psql "$DATABASE_URL" -f scripts/db_size.sql).
SELECT relname AS table,
       pg_size_pretty(pg_total_relation_size(relid)) AS total,
       pg_size_pretty(pg_relation_size(relid)) AS data,
       pg_size_pretty(pg_total_relation_size(relid) - pg_relation_size(relid)) AS indexes_and_toast,
       n_live_tup AS live_rows, n_dead_tup AS dead_rows
FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC;

SELECT pg_size_pretty(pg_database_size(current_database())) AS database_size;

SELECT timeframe, count(*) AS rows, min(ts) AS oldest, max(ts) AS newest FROM bars GROUP BY timeframe ORDER BY timeframe;
