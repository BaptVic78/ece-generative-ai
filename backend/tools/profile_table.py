"""Aggregate-only PostgreSQL profiling with optional per-table limits."""

from time import monotonic

import psycopg
from psycopg import sql


def profile_table(connection, schema_name, table_name, max_columns=None, timeout_seconds=None):
    result = {"schema": schema_name, "table": table_name, "columns": []}
    deadline = None if timeout_seconds is None else monotonic() + timeout_seconds
    with connection.cursor() as cursor:
        def execute(query, parameters=None):
            if deadline is not None:
                remaining_ms = int((deadline - monotonic()) * 1000)
                if remaining_ms <= 0:
                    raise psycopg.errors.QueryCanceled("Profiling time budget exceeded")
                cursor.execute("SELECT set_config('statement_timeout', %s, true)",
                               (str(min(remaining_ms, 10000)),))
            cursor.execute(query, parameters)

        query = """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position
        """
        parameters = [schema_name, table_name]
        if max_columns is not None:
            query += " LIMIT %s"
            parameters.append(max_columns + 1)
        execute(query, parameters)
        columns = cursor.fetchall()
        if max_columns is not None and len(columns) > max_columns:
            raise psycopg.errors.ProgramLimitExceeded("Profiling column limit exceeded")
        execute(sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(schema_name, table_name)))
        result["row_count"] = cursor.fetchone()[0]
        for (column_name,) in columns:
            execute(sql.SQL("""
                SELECT COUNT(*) - COUNT({}),
                       100.0 * (COUNT(*) - COUNT({})) / NULLIF(COUNT(*), 0),
                       COUNT({}) - COUNT(DISTINCT {})
                FROM {}
            """).format(
                sql.Identifier(column_name), sql.Identifier(column_name),
                sql.Identifier(column_name), sql.Identifier(column_name),
                sql.Identifier(schema_name, table_name),
            ))
            null_count, percentage, duplicate_count = cursor.fetchone()
            result["columns"].append({
                "name": column_name,
                "null_count": null_count,
                "null_percentage": None if percentage is None else float(percentage),
                "duplicate_count": duplicate_count,
            })
    return result
