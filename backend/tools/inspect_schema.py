"""Read-only, bounded inspection of accessible PostgreSQL metadata."""


def inspect_schema(connection, max_tables=None, max_columns=None, schema_name=None, table_names=None):
    result = {"tables": []}
    with connection.cursor() as cursor:
        query = """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_type = 'BASE TABLE'
              AND table_schema NOT IN ('pg_catalog', 'information_schema')
        """
        parameters = []
        if schema_name is not None:
            query += " AND table_schema = %s"
            parameters.append(schema_name)
        if table_names:
            query += " AND table_name = ANY(%s)"
            parameters.append(table_names)
        query += " ORDER BY table_schema, table_name"
        if max_tables is not None:
            query += " LIMIT %s"
            parameters.append(max_tables + 1)
        cursor.execute(query, parameters)
        tables = cursor.fetchall()
        if max_tables is not None:
            result["truncated"] = len(tables) > max_tables
            tables = tables[:max_tables]
        for table_schema, table_name in tables:
            query = """
                SELECT column_name, data_type, is_nullable
                FROM information_schema.columns
                WHERE table_schema = %s AND table_name = %s
                ORDER BY ordinal_position
            """
            parameters = [table_schema, table_name]
            if max_columns is not None:
                query += " LIMIT %s"
                parameters.append(max_columns + 1)
            cursor.execute(query, parameters)
            columns = cursor.fetchall()
            truncated = max_columns is not None and len(columns) > max_columns
            if max_columns is not None:
                columns = columns[:max_columns]
            table = {
                "schema": table_schema,
                "name": table_name,
                "columns": [{"name": name, "type": kind, "nullable": nullable == "YES"}
                            for name, kind, nullable in columns],
            }
            if max_columns is not None:
                table["columns_truncated"] = truncated
            result["tables"].append(table)
    return result
