import psycopg
from psycopg.rows import dict_row
from query_helper import execute_sql
import os

# Robust path resolution
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SQL_PATH = os.path.join(BASE_DIR, "sql_queries", "search_by_date_range.sql")

def search_games_by_date(start_date, end_date, limit, offset, sort_by):
    with open(SQL_PATH, "r", encoding="utf-8") as f:
        sql_content = f.read()

    # Split using our new simple marker
    query_a, query_b = sql_content.split("-- SPLIT --")

    with psycopg.connect(
        "postgresql://postgres:root@localhost:5432/chessmaster",
        row_factory=dict_row
    ) as conn:
        with conn.cursor() as cur:
            # Execute Query A (Data)
            execute_sql(cur, query_a, (start_date, end_date, limit, offset, sort_by))
            games = cur.fetchall()

            # Execute Query B (Live Count)
            execute_sql(cur, query_b, (start_date, end_date))
            total_matches = cur.fetchone()["total_matches"]

    return {"data": games, "total_matches": total_matches}

if __name__ == "__main__":
    print("Testing Date Range Search...")
    response = search_games_by_date(
        start_date='2025-01-01 00:00:00+00', 
        end_date='2025-01-31 23:59:59+00', 
        limit=5, 
        offset=0, 
        sort_by='newest'
    )
    print(f"Total matches found: {response['total_matches']}")
    if response['data']:
        print(f"First game ID: {response['data'][0]['game_id']}")