import duckdb

con = duckdb.connect("data/civicpulse.duckdb")

print("SITE DIMENSION:")
print(con.execute("""
    SELECT * FROM dim_site ORDER BY site
""").fetchdf().to_string(index=False))

print("\nTOTAL SITES:")
print(con.execute("""
    SELECT COUNT(*) FROM dim_site
""").fetchone()[0])

con.close()