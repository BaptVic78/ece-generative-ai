import json
import psycopg

def inspect_schema(connection):
    """Return a dictionary describing database tables and columns."""

    result = {"tables": []}

    with connection.cursor() as cursor:
        # retrieve all tables
        cursor.execute("""
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_type = 'BASE TABLE' 
            AND table_schema NOT IN ('pg_catalog', 'information_schema')
            ORDER BY table_schema, table_name;
        """)

        tables = cursor.fetchall()

        for schema_name, table_name in tables:
            cursor.execute("""
                SELECT column_name, data_type, is_nullable
                FROM information_schema.columns
                WHERE table_schema = %s
                AND table_name = %s
                ORDER BY ordinal_position;
            """, (schema_name, table_name))

            columns = cursor.fetchall()
            columns_list = []

            for column in columns:
                columns_list.append({
                    "name": column[0], 
                    "type": column[1], 
                    "nullable": column[2] == "YES"
                })

            table_demo = {
                "schema": schema_name,
                "name": table_name,
                "columns": columns_list
            }
            result["tables"].append(table_demo)

    return result



    
    