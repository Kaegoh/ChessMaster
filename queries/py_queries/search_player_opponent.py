import psycopg
from psycopg.rows import dict_row
from query_helper import execute_sql
import os

def search_games_by_player(player, opponent, limit, offset, sort_by):
    sql_path = os.path.join("queries/sql_queries", "search_by_player_and_opponent.sql")
    with open(sql_path, "r", encoding="utf-8") as f:
        sql_content = f.read()

    # Simple split using our new marker
    query_a, query_b = sql_content.split("-- SPLIT --")

    with psycopg.connect(
        "postgresql://postgres:root@localhost:5432/chessmaster",
        row_factory=dict_row
    ) as conn:
        with conn.cursor() as cur:
            # Execute Query A
            execute_sql(cur, query_a, (player, opponent, limit, offset, sort_by))
            games = cur.fetchall()

            # Execute Query B
            execute_sql(cur, query_b, (player, opponent))
            total_matches = cur.fetchone()["total_matches"]

    return {"data": games, "total_matches": total_matches}

if __name__ == "__main__":
    res = search_games_by_player('Hansiate88', None, 5, 0, 'newest')
    print(f"Player Only: {res['total_matches']} matches")