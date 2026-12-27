-- Starts The Analyst over at $100,000 with no history. Run it ONCE, after the Grok Analyst is deployed, on a database you have a
-- backup of. It deletes this bot's orders, fills, signals, positions, equity history and agent runs, and it cannot be undone.
--   psql "$DATABASE_URL" -f scripts/reset_analyst.sql
-- Stop the strategies and analyst services first, so nothing writes to the bot while it is reset, then start them again.
BEGIN;
DELETE FROM fills WHERE order_id IN (SELECT id FROM orders WHERE bot_id = (SELECT id FROM bots WHERE slug = 'analyst'));
DELETE FROM orders WHERE bot_id = (SELECT id FROM bots WHERE slug = 'analyst');
DELETE FROM signals WHERE bot_id = (SELECT id FROM bots WHERE slug = 'analyst');
DELETE FROM positions WHERE bot_id = (SELECT id FROM bots WHERE slug = 'analyst');
DELETE FROM equity_snapshots WHERE bot_id = (SELECT id FROM bots WHERE slug = 'analyst');
DELETE FROM agent_runs;
DELETE FROM market_notes;
UPDATE cash SET amount = 100000 WHERE bot_id = (SELECT id FROM bots WHERE slug = 'analyst');
-- Show what is left: one row, 100000 in cash, nothing else.
SELECT b.slug, c.amount AS cash,
       (SELECT count(*) FROM orders WHERE bot_id = b.id) AS orders,
       (SELECT count(*) FROM positions WHERE bot_id = b.id) AS positions
FROM bots b JOIN cash c ON c.bot_id = b.id WHERE b.slug = 'analyst';
COMMIT;
