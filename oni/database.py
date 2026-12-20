
import psycopg
from oni.config import settings


def get_connection():
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured")

    return psycopg.connect(
        settings.database_url,
        sslmode="require",
        connect_timeout=10
    )


def execute_query(query, params=None, fetch=False):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(query, params or ())

            if fetch:
                return cursor.fetchall()

            return cursor.rowcount
