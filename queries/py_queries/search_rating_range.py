import psycopg
from psycopg.rows import dict_row
from query_helper import execute_sql
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SQL_PATH = os.path.join(BASE_DIR, "sql_queries", "search_by_rating_range.sql")

def search_games_by_rating(rating_target, min_rating, max_rating, limit, offset, sort_by):
    with open(SQL_PATH, "r", encoding="utf-8") as f:
        sql_content = f.read()

    query_a, query_b = sql_content.split("-- SPLIT --")

    with psycopg.connect(
        "postgresql://postgres:root@localhost:5432/chessmaster",
        row_factory=dict_row
    ) as conn:
        with conn.cursor() as cur:
            # Execute Query A
            execute_sql(cur, query_a, (rating_target, min_rating, max_rating, limit, offset, sort_by))
            games = cur.fetchall()

            # Execute Query B
            execute_sql(cur, query_b, (rating_target, min_rating, max_rating))
            total_matches = cur.fetchone()["total_matches"]

    return {"data": games, "total_matches": total_matches}

if __name__ == "__main__":
    print("Testing Rating Range Search...")
    res = search_games_by_rating('white', 2000, 2200, 5, 0, 'newest')
    print(f"White Rating 2000-2200: {res['total_matches']} matches")