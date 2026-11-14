import psycopg


def business_db_connection(settings):
    """Ouvrir la base métier de l'utilisateur pour une investigation en lecture seule."""
    return psycopg.connect(
        host=settings["host"],
        port=settings["port"],
        dbname=settings["dbname"],
        user=settings["user"],
        password=settings["password"],
        connect_timeout=5,
        application_name="data_quality_investigation",
        options="-c default_transaction_read_only=on",
    )
