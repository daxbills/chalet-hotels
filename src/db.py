"""Shared database connection helper.

Credentials are read from environment variables (or a local .env file),
never hard-coded. See .env.example.
"""
import os

import pymysql
from dotenv import load_dotenv

load_dotenv()

DB_NAME = os.getenv("DB_NAME", "chalet_hotels")


def get_connection(database=DB_NAME):
    """Open a connection. Pass database=None to connect to the server only."""
    return pymysql.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=database,
        charset="utf8mb4",
        autocommit=False,
        client_flag=pymysql.constants.CLIENT.MULTI_STATEMENTS,
    )


def print_rows(cursor, title=None, max_rows=20):
    """Print the last query result as a simple text table."""
    rows = cursor.fetchall()
    cols = [d[0] for d in cursor.description]
    if title:
        print(f"\n{title}")
    widths = [max(len(str(c)), *(len(str(r[i])) for r in rows[:max_rows])) if rows else len(str(c))
              for i, c in enumerate(cols)]
    line = "+".join("-" * (w + 2) for w in widths)
    print(line)
    print("|".join(f" {str(c):<{w}} " for c, w in zip(cols, widths)))
    print(line)
    for r in rows[:max_rows]:
        print("|".join(f" {str(v):<{w}} " for v, w in zip(r, widths)))
    print(line)
    if len(rows) > max_rows:
        print(f"... {len(rows) - max_rows} more rows")
    print(f"({len(rows)} row(s))")
    return rows
