"""Atomic publication of validated records."""

def publish(conn, prepared):
    """Serialize writers and publish reference data and history in one transaction."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(731062)")
        previous = conn.execute("SELECT captured_at FROM core.publication WHERE singleton").fetchone()
        if previous and prepared.captured_at < previous[0]:
            raise ValueError("Snapshot predates published data; rebuild into an empty database instead")
        with conn.cursor() as cursor:
            cursor.executemany("""INSERT INTO core.countries VALUES (%s,%s,%s,%s)
                ON CONFLICT (country_code) DO UPDATE SET country_name=excluded.country_name,
                capital=excluded.capital, population=excluded.population""", prepared.countries)
            cursor.executemany("""INSERT INTO core.currencies VALUES (%s,%s,%s)
                ON CONFLICT (currency_code) DO UPDATE SET currency_name=excluded.currency_name,
                currency_symbol=excluded.currency_symbol""", prepared.currencies)
            # Mappings are a current snapshot; remove associations no longer in the source.
            cursor.execute("DELETE FROM core.country_currencies")
            cursor.executemany("INSERT INTO core.country_currencies VALUES (%s,%s)", prepared.mappings)
            cursor.execute("DELETE FROM core.countries WHERE NOT (country_code = ANY(%s))",
                           ([row[0] for row in prepared.countries],))
            cursor.execute("DELETE FROM core.currencies WHERE NOT (currency_code = ANY(%s))",
                           ([row[0] for row in prepared.currencies],))
            cursor.executemany("""INSERT INTO core.exchange_rates VALUES (%s,%s,%s,%s)
                ON CONFLICT (rate_date,base_currency,quote_currency) DO UPDATE SET rate=excluded.rate""",
                               prepared.rates)
            cursor.execute("""INSERT INTO core.publication (singleton,captured_at,published_at)
                VALUES (true,%s,now()) ON CONFLICT (singleton) DO UPDATE
                SET captured_at=excluded.captured_at,published_at=excluded.published_at""",
                           (prepared.captured_at,))
