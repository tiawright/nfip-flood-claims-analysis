"""Load the raw JSONL files into data/nfip.duckdb and export each to parquet."""

from pathlib import Path

import duckdb

DATA = Path(__file__).resolve().parent.parent / "data"
RAW = DATA / "raw"
TABLES = {"raw_claims": "claims_gulf", "raw_policies": "policies_al"}

con = duckdb.connect(str(DATA / "nfip.duckdb"))
for table, stem in TABLES.items():
    con.execute(
        f"""CREATE OR REPLACE TABLE {table} AS
            SELECT * FROM read_json_auto('{RAW / (stem + ".jsonl")}',
                                         format='newline_delimited', sample_size=-1)"""
    )
    con.execute(f"COPY {table} TO '{RAW / (stem + '.parquet')}' (FORMAT parquet)")
    n = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    print(f"{table}: {n:,} rows -> {stem}.parquet")
con.close()
