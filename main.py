from sqlalchemy import text
from database import engine

try:
    with engine.connect() as connection:

        result = connection.execute(
            text("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                ORDER BY table_name
            """)
        )

        print("Connected successfully!")

        print("Available tables:")

        for row in result:
            print(row[0])

except Exception as e:
    print("Database connection failed:", e)

finally:
    engine.dispose()