## Database Views & Maintenance

To keep pages fast, the application uses **materialized views** to pre-calculate complex statistics (player win rates, opening win percentages, etc.). Because they are materialized, the data is saved to disk and must be explicitly refreshed when new games are imported.

### Installation
To create the views and their required indexes, run the SQL files in your PostgreSQL database:

```bash
psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -W \
  -f database/postgres/views/v_opening_stats.sql

psql -h localhost -p 5432 -U chessmaster_app -d chessmaster -W \
  -f database/postgres/views/v_player_stats.sql
```