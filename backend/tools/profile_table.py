import psycopg
from psycopg import sql

def profile_table(connection, schema_name, table_name):
    """return a dictionary describing data for a given table."""
    result = {"schema": schema_name, "table": table_name}

    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("SELECT COUNT(*) FROM {}").format(
            sql.Identifier(schema_name, table_name)
            )   
        )   
        row_count = cursor.fetchone()[0]
        result["row_count"] = row_count

        result["columns"] = []

        cursor.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s
            AND table_name = %s
            ORDER BY ordinal_position
        """, (schema_name, table_name))
        columns = cursor.fetchall()

        for column in columns :
            column_name = column[0]
            cursor.execute(
                sql.SQL("""
                    SELECT 
                    COUNT(*) - COUNT({}) AS null_count, 
                    100.0 * (COUNT(*) - COUNT({})) / NULLIF(COUNT(*), 0) AS null_percentage,
                    COUNT({}) - COUNT(DISTINCT {})
                    FROM {}
                """).format(
                    sql.Identifier(column_name),
                    sql.Identifier(column_name),
                    sql.Identifier(column_name),
                    sql.Identifier(column_name),
                    sql.Identifier(schema_name, table_name)          
                )
            )
            null_count, null_percentage, duplicate_count = cursor.fetchone()
            null_percentage = (float(null_percentage) if null_percentage is not None else None)
            result["columns"].append({
                "name": column_name, 
                "null_count": null_count, 
                "null_percentage": null_percentage, 
                "duplicate_count": duplicate_count
            })

    return result