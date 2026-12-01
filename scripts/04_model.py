"""Build the star schema from the clean tables (Step 2).

Source of truth: "Star schema draft (step 04_model.py)" in the NFIP data cleanup
plan Claude Doc, plus the modeling choices decided on 2026-11-30:
  - is_in_force is computed as of 2026-09-30, the last date with complete policy starts
  - dollars are adjusted to 2025 with CPI-U; 2026 stays null (no annual average yet)
  - claims use the year of loss, policies the effective year
  - a county that is missing or disagrees with the state becomes "Unknown county"

Reads the clean tables only. Everything is built and tested in one transaction:
if any test fails, nothing is saved. Claims and policies never join row by row.
"""

import csv
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "nfip.duckdb"
MODEL_DIR = ROOT / "data" / "model"
REPORT = ROOT / "docs" / "04_model_report.md"
CPI_SEED = ROOT / "seeds" / "cpi_u_annual_avg.csv"
COUNTY_SEED = ROOT / "seeds" / "census_counties_2020.csv"

# Pinned facts ---------------------------------------------------------------
ROWS = {"claims": 1_440_082, "policies": 692_868}
NET_PAID = Decimal("62101970584.67")
PREMIUM = Decimal("653226370.00")
BASE_YEAR = 2025
IN_FORCE_AS_OF = "DATE '2026-09-30'"
CAVEAT_TAG = "Model (step 04)"
STATES = ("AL", "FL", "LA", "MS", "TX")
FIPS = "CASE {s} WHEN 'AL' THEN '01' WHEN 'FL' THEN '12' WHEN 'LA' THEN '22' WHEN 'MS' THEN '28' WHEN 'TX' THEN '48' END"

# FEMA's occupancy definitions. Groups come from the clean tables (A10).
OCCUPANCY_LABELS = {
    1: "Single family residence", 2: "2 to 4 unit residential building",
    3: "Residential building with more than 4 units", 4: "Non-residential building",
    6: "Non-residential business",
    11: "Single-family residential building (not mobile home, not a unit in a multi-unit building)",
    12: "Residential non-condo building, 2 to 4 units, all units insured",
    13: "Residential non-condo building, 5 or more units, all units insured",
    14: "Residential mobile/manufactured home", 15: "Residential condo association building",
    16: "Single residential unit within a multi-unit building",
    17: "Non-residential mobile/manufactured home", 18: "Non-residential building",
    19: "Non-residential unit within a multi-unit building",
}
CAUSE_LABELS = {
    "0": "Other causes", "1": "Tidal water overflow", "2": "Stream, river, or lake overflow",
    "3": "Alluvial fan overflow", "4": "Accumulation of rainfall or snowmelt", "7": "Erosion-demolition",
    "8": "Erosion-removal", "9": "Earth movement, landslide, land subsidence, sinkholes, etc.",
    "A": "Closed basin lake", "B": "Expedited claim handling without site inspection",
    "C": "Expedited claim handling, follow-up site inspection",
    "D": "Expedited claim handling, remote adjustment pilot",
}
CAVEATS = [
    ("*_2025usd columns",
     "Adjusted to 2025 dollars: nominal x (2025 CPI-U / CPI-U of the record's year). CPI-U is the BLS annual average, all "
     "items, U.S. city average, not seasonally adjusted (series CUUR0000SA0). Claims use the year of loss; policies use the "
     "effective year. Nominal columns are kept."),
    ("*_2025usd columns",
     "Null for 2026 losses and policies, because BLS has not published a 2026 annual average. Do not read null as zero."),
    ("*_2025usd columns",
     "CPI for the year of loss slightly overstates claims paid in later years. CPI-U measures consumer prices, not building costs."),
    ("cpi_lookup 2025", "The 2025 average covers 11 months: BLS has no October 2025 value."),
    ("is_in_force",
     "As of 2026-09-30, the last date with complete policy starts in this data. True when the policy started on or before that "
     "date, ends after it, was not voided (code 60) and was not cancelled by it. It is not the status on any other date."),
    ("dim_geography",
     "When a county is missing or disagrees with the state, the record uses the state's Unknown county row. Policies have no "
     "county field, so theirs comes from the first 5 digits of censusGeoid."),
    ("dim_event.is_generic",
     "True only when a name spans more than one year of loss, computed from the data. Every other name identifies one event "
     "by name and year, so Mid-summer severe storms 2016 is a real event. Why: in the 2026-11 data, 15 of the 19 descriptive "
     "names (such as Heavy rains) appear in only one year. Exception: names that start with Tropical Storm or Hurricane are "
     "never generic, because storm names are reused (Allison in 1989 and 2001) and name plus year is still one storm. Always "
     "group by name and year."),
    ("dim_event.event_name_normalized",
     "Lower-cased event name, for grouping spellings that differ only in capitalization (Spring Storm 2009, Spring storm 2015). "
     "event_name is FEMA's spelling, unchanged. Group by it with event_year; events are never merged across years."),
    ("dim_event No event recorded",
     "Claims with no FEMA event name share one row (event_key 0). They are not one event."),
    ("fact_claims, fact_policies",
     "Claims and policies have no shared id. Compare them only as totals by shared dimensions, never row by row."),
]

# Fact -> [(foreign key, dimension, dimension key)]
FOREIGN_KEYS = {
    "fact_claims": [
        ("loss_date_key", "dim_date", "date_key"), ("geo_key", "dim_geography", "geo_key"),
        ("flood_zone_key", "dim_flood_zone", "flood_zone_key"), ("occupancy_key", "dim_occupancy", "occupancy_key"),
        ("event_key", "dim_event", "event_key"), ("cause_key", "dim_cause", "cause_key"),
    ],
    "fact_policies": [
        ("effective_date_key", "dim_date", "date_key"), ("termination_date_key", "dim_date", "date_key"),
        ("geo_key", "dim_geography", "geo_key"), ("flood_zone_key", "dim_flood_zone", "flood_zone_key"),
        ("occupancy_key", "dim_occupancy", "occupancy_key"),
    ],
}
DIM_KEYS = {"dim_date": "date_key", "dim_geography": "geo_key", "dim_flood_zone": "flood_zone_key",
            "dim_occupancy": "occupancy_key", "dim_event": "event_key", "dim_cause": "cause_key",
            "dim_anomaly_type": "anomaly_code"}
FACT_KEYS = {"fact_claims": ("claim_id", "claims"), "fact_policies": ("policy_id", "policies")}
EXPORTS = [*FACT_KEYS, *DIM_KEYS, "bridge_record_anomaly", "cpi_lookup", "data_caveats"]

results, failures = [], []


def check(name, ok, detail):
    results.append((name, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)
    if not ok:
        failures.append(f"{name}: {detail}")


def one(con, sql):
    return con.execute(sql).fetchone()[0]


def columns(con, table):
    return [r[0] for r in con.execute("SELECT column_name FROM information_schema.columns "
                                      "WHERE table_name = ? ORDER BY ordinal_position", [table]).fetchall()]


def fingerprint(con, table):
    return con.execute(f"SELECT count(*), bit_xor(hash(t)), sum(hash(t)::HUGEINT) FROM {table} t").fetchone()


def date_key(expr):
    return f"CAST(strftime({expr}, '%Y%m%d') AS INTEGER)"


def read_seed(path):
    """Rows of a seed CSV, skipping its '#' source notes."""
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(line for line in f if not line.startswith("#")))
    return rows[1:]


def build(con):
    con.execute("CREATE OR REPLACE TEMP TABLE cpi_seed (year INTEGER, cpi_u_annual_avg DECIMAL(9,3))")
    con.executemany("INSERT INTO cpi_seed VALUES (?, ?)", read_seed(CPI_SEED))
    con.execute("CREATE OR REPLACE TEMP TABLE county_seed (state VARCHAR, county_fips VARCHAR, county_name VARCHAR)")
    con.executemany("INSERT INTO county_seed VALUES (?, ?, ?)", read_seed(COUNTY_SEED))

    con.execute(f"""CREATE OR REPLACE TABLE cpi_lookup AS
        WITH s AS (SELECT * FROM cpi_seed)
        SELECT year, cpi_u_annual_avg,
               (SELECT cpi_u_annual_avg FROM s WHERE year = {BASE_YEAR})::DOUBLE / cpi_u_annual_avg AS factor_to_{BASE_YEAR}
        FROM s ORDER BY year""")

    con.execute(f"""CREATE OR REPLACE TABLE dim_date AS
        WITH bounds AS (
            SELECT min(d) AS lo, max(d) AS hi FROM (
                SELECT "dateOfLoss" AS d FROM claims
                UNION ALL SELECT "policyEffectiveDate" FROM policies
                UNION ALL SELECT "policyTerminationDate" FROM policies)),
        days AS (SELECT unnest(generate_series(date_trunc('year', lo), make_date(year(hi), 12, 31), INTERVAL 1 DAY))::DATE AS d
                 FROM bounds)
        SELECT {date_key('d')} AS date_key, d AS date, year(d)::INTEGER AS year, quarter(d)::INTEGER AS quarter,
               month(d)::INTEGER AS month, monthname(d) AS month_name, day(d)::INTEGER AS day,
               month(d) BETWEEN 6 AND 11 AS is_hurricane_season
        FROM days ORDER BY d""")

    con.execute(f"""CREATE OR REPLACE TABLE dim_geography AS
        WITH g AS (
            SELECT state, county_fips, county_name, false AS is_unknown_county
            FROM county_seed
            UNION ALL SELECT s, NULL, 'Unknown county', true FROM unnest({list(STATES)}) t(s))
        SELECT row_number() OVER (ORDER BY state, county_fips NULLS FIRST)::INTEGER AS geo_key, * FROM g""")

    # Group comes from the clean tables, so the model never re-derives a clean rule.
    con.execute("""CREATE OR REPLACE TABLE dim_flood_zone AS
        WITH z AS (SELECT DISTINCT "ratedFloodZone" AS code, flood_zone_group FROM claims
                   UNION SELECT DISTINCT "ratedFloodZone", flood_zone_group FROM policies)
        SELECT 0 AS flood_zone_key, 'Unknown' AS flood_zone_code, 'Unknown' AS zone_group
        UNION ALL SELECT row_number() OVER (ORDER BY code)::INTEGER, code, flood_zone_group FROM z WHERE code IS NOT NULL""")

    con.execute("CREATE OR REPLACE TEMP TABLE occ_label (code BIGINT, label VARCHAR)")
    con.executemany("INSERT INTO occ_label VALUES (?, ?)", list(OCCUPANCY_LABELS.items()))
    con.execute("""CREATE OR REPLACE TABLE dim_occupancy AS
        WITH o AS (SELECT DISTINCT "occupancyType" AS code, occupancy_group FROM claims
                   UNION SELECT DISTINCT "occupancyType", occupancy_group FROM policies)
        SELECT 0 AS occupancy_key, NULL::BIGINT AS occupancy_code, 'Unknown' AS label, 'Unknown' AS code_set, 'Unknown' AS occupancy_group
        UNION ALL SELECT row_number() OVER (ORDER BY code)::INTEGER, code, l.label,
               CASE WHEN code >= 11 THEN 'Risk Rating 2.0 (11-19)' ELSE 'Older (1-6)' END, occupancy_group
        FROM o LEFT JOIN occ_label l USING (code) WHERE code IS NOT NULL""")

    # Generic (R11) = FEMA's exact name spans more than one year of loss. Computed, never listed.
    # Named storms are exempt: names are reused, but name + year is one storm (Allison 1989, 2001).
    con.execute("""CREATE OR REPLACE TABLE dim_event AS
        WITH e AS (SELECT DISTINCT "floodEvent" AS name, "yearOfLoss"::INTEGER AS year FROM claims WHERE "floodEvent" IS NOT NULL)
        SELECT 0 AS event_key, 'No event recorded' AS event_name, 'no event recorded' AS event_name_normalized,
               NULL::INTEGER AS event_year, false AS is_generic
        UNION ALL SELECT row_number() OVER (ORDER BY year, name)::INTEGER, name, lower(name), year,
               count(*) OVER (PARTITION BY name) > 1
                   AND NOT (starts_with(name, 'Tropical Storm') OR starts_with(name, 'Hurricane')) FROM e""")

    con.execute("CREATE OR REPLACE TEMP TABLE cause_label (code VARCHAR, label VARCHAR)")
    con.executemany("INSERT INTO cause_label VALUES (?, ?)", list(CAUSE_LABELS.items()))
    con.execute("""CREATE OR REPLACE TABLE dim_cause AS
        WITH k AS (SELECT DISTINCT "causeOfDamage" AS code FROM claims WHERE "causeOfDamage" IS NOT NULL)
        SELECT 0 AS cause_key, NULL::VARCHAR AS cause_code, 'Unknown' AS label
        UNION ALL SELECT row_number() OVER (ORDER BY code)::INTEGER, code, coalesce(l.label, 'Unknown')
        FROM k LEFT JOIN cause_label l USING (code)""")

    con.execute("CREATE OR REPLACE TABLE dim_anomaly_type AS SELECT anomaly_code, name, explanation FROM anomaly_types")
    con.execute("CREATE OR REPLACE TABLE bridge_record_anomaly AS SELECT record_table, record_id, anomaly_code FROM record_anomalies")

    def geo_join(state, county):
        """Match the county when it agrees with the state, otherwise the state's Unknown row."""
        ok = f"({county} IS NOT NULL AND left({county}, 2) = {FIPS.format(s=state)})"
        return (f"LEFT JOIN dim_geography g ON g.state = {state} AND "
                f"CASE WHEN {ok} THEN g.county_fips = {county} ELSE g.is_unknown_county END")

    def usd(expr):
        return f"round({expr} * x.factor_to_{BASE_YEAR}, 2)::DECIMAL(18,2)"

    b, n, i = ('c."netBuildingPaymentAmount"::DECIMAL(18,2)', 'c."netContentsPaymentAmount"::DECIMAL(18,2)',
               'c."netIccPaymentAmount"::DECIMAL(18,2)')
    con.execute(f"""CREATE OR REPLACE TABLE fact_claims AS
        SELECT c.id AS claim_id, {date_key('c."dateOfLoss"')} AS loss_date_key, g.geo_key,
               z.flood_zone_key, o.occupancy_key, e.event_key, k.cause_key,
               left(c."censusGeoid", 11) AS census_tract, c."reportedZipCode" AS zip,
               {b} AS net_building_paid, {n} AS net_contents_paid, {i} AS net_icc_paid, ({b} + {n} + {i})::DECIMAL(18,2) AS total_paid,
               {usd(b)} AS net_building_paid_2025usd, {usd(n)} AS net_contents_paid_2025usd, {usd(i)} AS net_icc_paid_2025usd,
               {usd(f'({b} + {n} + {i})')} AS total_paid_2025usd,
               c."waterDepth" AS water_depth, c.is_counted_claim, c.in_policy_era, c.firm_status
        FROM claims c
        {geo_join('c.state', 'c."countyCode"')}
        LEFT JOIN dim_flood_zone z ON z.flood_zone_code = coalesce(c."ratedFloodZone", 'Unknown')
        LEFT JOIN dim_occupancy o ON o.occupancy_code IS NOT DISTINCT FROM c."occupancyType"
        LEFT JOIN dim_event e ON e.event_name = coalesce(c."floodEvent", 'No event recorded')
             AND e.event_year IS NOT DISTINCT FROM CASE WHEN c."floodEvent" IS NULL THEN NULL ELSE c."yearOfLoss" END
        LEFT JOIN dim_cause k ON k.cause_code IS NOT DISTINCT FROM c."causeOfDamage"
        LEFT JOIN cpi_lookup x ON x.year = c."yearOfLoss" """)

    pr, pc = 'p."totalInsurancePremiumOfThePolicy"::DECIMAL(18,2)', 'p."policyCost"::DECIMAL(18,2)'
    con.execute(f"""CREATE OR REPLACE TABLE fact_policies AS
        SELECT p.id AS policy_id, {date_key('p."policyEffectiveDate"')} AS effective_date_key,
               {date_key('p."policyTerminationDate"')} AS termination_date_key, g.geo_key, z.flood_zone_key, o.occupancy_key,
               left(p."censusGeoid", 11) AS census_tract, p."reportedZipCode" AS zip,
               p."policyCount" AS policy_count, {pr} AS premium, {pc} AS policy_cost,
               {usd(pr)} AS premium_2025usd, {usd(pc)} AS policy_cost_2025usd,
               p."totalBuildingInsuranceCoverage"::DECIMAL(18,2) AS building_coverage,
               p."totalContentsInsuranceCoverage"::DECIMAL(18,2) AS contents_coverage,
               p.not_cancelled,
               p."policyEffectiveDate" <= {IN_FORCE_AS_OF} AND p."policyTerminationDate" > {IN_FORCE_AS_OF}
                   AND NOT p.is_voided_before_start
                   AND (p."cancellationDateOfFloodPolicy" IS NULL OR p."cancellationDateOfFloodPolicy" > {IN_FORCE_AS_OF}) AS is_in_force,
               {IN_FORCE_AS_OF} AS in_force_as_of, p.in_policy_era, p.firm_status
        FROM policies p
        {geo_join('p."propertyState"', 'left(p."censusGeoid", 5)')}
        LEFT JOIN dim_flood_zone z ON z.flood_zone_code = coalesce(p."ratedFloodZone", 'Unknown')
        LEFT JOIN dim_occupancy o ON o.occupancy_code IS NOT DISTINCT FROM p."occupancyType"
        LEFT JOIN cpi_lookup x ON x.year = year(p."policyEffectiveDate")""")

    # Idempotent: replace only this script's caveats.
    con.execute("DELETE FROM data_caveats WHERE applies_from = ?", [CAVEAT_TAG])
    con.executemany("INSERT INTO data_caveats VALUES (?, ?, ?)", [(f, c, CAVEAT_TAG) for f, c in CAVEATS])


def run_tests(con, before, caveats_before):
    print("\nTests", flush=True)

    def same(name, got, want):
        check(name, got == want, f"{got:,} (expected {want:,})")

    # 1. Row counts
    for fact, (key, clean) in FACT_KEYS.items():
        n = one(con, f"SELECT count(*) FROM {fact}")
        check(f"T1 {fact} rows equal clean {clean}", n == one(con, f"SELECT count(*) FROM {clean}") == ROWS[clean], f"{n:,}")
        missing = one(con, f"SELECT count(*) FROM (SELECT id FROM {clean} EXCEPT SELECT {key} FROM {fact})")
        same(f"T1 {fact}.{key} distinct", one(con, f"SELECT count(DISTINCT {key}) FROM {fact}"), ROWS[clean])
        same(f"T1 clean {clean} ids missing from {fact}", missing, 0)

    # 2. Dimension keys unique and non-null; every fact row matches exactly one row
    for dim, key in DIM_KEYS.items():
        bad = one(con, f"SELECT count(*) - count(DISTINCT {key}) FROM {dim}")
        same(f"T2 {dim}.{key} duplicate or null keys", bad, 0)
    for fact, fks in FOREIGN_KEYS.items():
        key = FACT_KEYS[fact][0]
        for fk, dim, dk in fks:
            bad = one(con, f"""SELECT count(*) FROM (SELECT f.{key}, count(d.{dk}) AS n FROM {fact} f
                               LEFT JOIN {dim} d ON d.{dk} = f.{fk} GROUP BY f.{key} HAVING n <> 1)""")
            same(f"T2 {fact}.{fk} rows not matching exactly one {dim}", bad, 0)

    # 3. Totals to the cent
    paid = one(con, "SELECT sum(total_paid)::DECIMAL(38,2) FROM fact_claims")
    check("T3 net paid total", paid == NET_PAID, f"{paid:,} (03: {NET_PAID:,})")
    prem = one(con, "SELECT sum(premium)::DECIMAL(38,2) FROM fact_policies")
    check("T3 premium total", prem == PREMIUM, f"{prem:,} (03: {PREMIUM:,})")
    for fact, clean, key, pairs in [
        ("fact_claims", "claims", "claim_id", [("net_building_paid", "netBuildingPaymentAmount"), ("net_contents_paid", "netContentsPaymentAmount"), ("net_icc_paid", "netIccPaymentAmount")]),
        ("fact_policies", "policies", "policy_id", [("premium", "totalInsurancePremiumOfThePolicy"), ("policy_cost", "policyCost"), ("policy_count", "policyCount"), ("building_coverage", "totalBuildingInsuranceCoverage"), ("contents_coverage", "totalContentsInsuranceCoverage")]),
    ]:
        for m, src in pairs:
            bad = one(con, f'SELECT count(*) FROM {fact} f JOIN {clean} c ON c.id = f.{key} WHERE f.{m}::DOUBLE IS DISTINCT FROM c."{src}"::DOUBLE')
            same(f"T3 {fact}.{m} rows that differ from clean", bad, 0)
    bad = one(con, """SELECT count(*) FROM (
        SELECT state, count(*) n, sum("netBuildingPaymentAmount"::DECIMAL(18,2) + "netContentsPaymentAmount"::DECIMAL(18,2) + "netIccPaymentAmount"::DECIMAL(18,2)) p FROM claims GROUP BY 1
        EXCEPT SELECT g.state, count(*), sum(f.total_paid) FROM fact_claims f JOIN dim_geography g USING (geo_key) GROUP BY 1)""")
    same("T3 states whose claim count or paid differs through dim_geography", bad, 0)
    same("T3 premium through dim_geography, AL",
         one(con, "SELECT sum(premium)::DECIMAL(38,2) FROM fact_policies JOIN dim_geography USING (geo_key) WHERE state = 'AL'"), PREMIUM)

    # 4. No orphans
    for fact, fks in FOREIGN_KEYS.items():
        for fk, dim, dk in fks:
            same(f"T4 orphan {fact}.{fk}", one(con, f"SELECT count(*) FROM {fact} f ANTI JOIN {dim} d ON d.{dk} = f.{fk}"), 0)
    for fact, (key, clean) in FACT_KEYS.items():
        same(f"T4 orphan bridge records, {clean}",
             one(con, f"SELECT count(*) FROM bridge_record_anomaly b ANTI JOIN {fact} f ON f.{key} = b.record_id WHERE b.record_table = '{clean}'"), 0)
    same("T4 orphan bridge anomaly codes", one(con, "SELECT count(*) FROM bridge_record_anomaly b ANTI JOIN dim_anomaly_type USING (anomaly_code)"), 0)
    same("T4 bridge rows for any other table", one(con, "SELECT count(*) FROM bridge_record_anomaly WHERE record_table NOT IN ('claims', 'policies')"), 0)

    # 5. Bridge
    n = one(con, "SELECT count(*) FROM bridge_record_anomaly")
    same("T5 bridge rows equal record_anomalies", n, one(con, "SELECT count(*) FROM record_anomalies"))
    diff = one(con, """SELECT (SELECT count(*) FROM (FROM record_anomalies EXCEPT ALL FROM bridge_record_anomaly))
                     + (SELECT count(*) FROM (FROM bridge_record_anomaly EXCEPT ALL FROM record_anomalies))""")
    same("T5 bridge rows that differ from record_anomalies", diff, 0)
    same("T5 anomaly types", one(con, "SELECT count(*) FROM dim_anomaly_type"), one(con, "SELECT count(*) FROM anomaly_types"))

    # 6. Dimensions carry the right attributes
    for fact, (key, clean) in FACT_KEYS.items():
        same(f"T6 {clean} whose zone or occupancy group differs from clean", one(con, f"""
            SELECT count(*) FROM {fact} f JOIN {clean} c ON c.id = f.{key} JOIN dim_flood_zone z USING (flood_zone_key)
            JOIN dim_occupancy o USING (occupancy_key)
            WHERE z.zone_group <> c.flood_zone_group OR o.occupancy_group <> c.occupancy_group"""), 0)
    same("T6 occupancy codes without a label", one(con, "SELECT count(*) FROM dim_occupancy WHERE label IS NULL"), 0)
    same("T6 claims with cause Unknown", one(con, "SELECT count(*) FROM fact_claims JOIN dim_cause USING (cause_key) WHERE label = 'Unknown'"),
         one(con, 'SELECT count(*) FROM claims WHERE cause_code_is_undefined OR "causeOfDamage" IS NULL'))
    same("T6 claims whose event name or year differs", one(con, """SELECT count(*) FROM fact_claims f JOIN claims c ON c.id = f.claim_id JOIN dim_event e USING (event_key)
        WHERE nullif(e.event_name, 'No event recorded') IS DISTINCT FROM c."floodEvent" OR (c."floodEvent" IS NOT NULL AND e.event_year <> c."yearOfLoss")"""), 0)
    same("T6 event names whose is_generic disagrees with the years in clean claims", one(con, """
        SELECT count(*) FROM dim_event e
        JOIN (SELECT "floodEvent" AS name, min("yearOfLoss") <> max("yearOfLoss")
                     AND NOT regexp_matches("floodEvent", '^(Tropical Storm|Hurricane)') AS multi FROM claims GROUP BY 1) c ON c.name = e.event_name
        WHERE e.event_key <> 0 AND e.is_generic <> c.multi"""), 0)
    flagged = [r[0] for r in con.execute("SELECT DISTINCT event_name FROM dim_event WHERE is_generic ORDER BY 1").fetchall()]
    check("T6 flag covers exactly the four expected names",
          flagged == ["Early winter storms", "Flooding", "Mid-spring storms", "Torrential rain"], ", ".join(flagged))
    same("T6 named storms flagged generic", one(con, """SELECT count(*) FROM dim_event WHERE is_generic
        AND (starts_with(event_name, 'Tropical Storm') OR starts_with(event_name, 'Hurricane'))"""), 0)
    same("T6 Tropical Storm Allison stays two events", one(con, "SELECT count(*) FROM dim_event WHERE event_name = 'Tropical Storm Allison'"), 2)
    same("T6 Mid-summer severe storms 2016 is one real event", one(con, """SELECT count(*) FROM dim_event
        WHERE event_name = 'Mid-summer severe storms' AND event_year = 2016 AND NOT is_generic"""), 1)
    same("T6 duplicate event name + year", one(con, "SELECT count(*) - count(DISTINCT (event_name, event_year)) FROM dim_event"), 0)
    same("T6 events equal distinct name + year in clean claims, plus the no-event row", one(con, "SELECT count(*) FROM dim_event"),
         one(con, 'SELECT count(*) + 1 FROM (SELECT DISTINCT "floodEvent", "yearOfLoss" FROM claims WHERE "floodEvent" IS NOT NULL)'))
    same("T6 normalized names that differ from lower(event_name)", one(con, "SELECT count(*) FROM dim_event WHERE event_name_normalized <> lower(event_name)"), 0)
    same("T6 'spring storm' stays two events", one(con, "SELECT count(*) FROM dim_event WHERE event_name_normalized = 'spring storm'"), 2)
    same("T6 claims in the no-event row", one(con, "SELECT count(*) FROM fact_claims JOIN dim_event USING (event_key) WHERE event_key = 0 AND NOT is_generic"), 246_937)
    same("T6 generic 'Flooding' claims", one(con, "SELECT count(*) FROM fact_claims JOIN dim_event USING (event_key) WHERE event_name = 'Flooding' AND is_generic"), 202_871)
    same("T6 claims whose loss date differs", one(con, 'SELECT count(*) FROM fact_claims f JOIN claims c ON c.id = f.claim_id JOIN dim_date d ON d.date_key = f.loss_date_key WHERE d.date <> c."dateOfLoss"'), 0)
    same("T6 policies whose dates differ", one(con, '''SELECT count(*) FROM fact_policies f JOIN policies p ON p.id = f.policy_id JOIN dim_date a ON a.date_key = f.effective_date_key
        JOIN dim_date b ON b.date_key = f.termination_date_key WHERE a.date <> p."policyEffectiveDate" OR b.date <> p."policyTerminationDate"'''), 0)
    same("T6 gaps in dim_date", one(con, "SELECT date_diff('day', min(date), max(date)) + 1 - count(*) FROM dim_date"), 0)
    same("T6 counties", one(con, "SELECT count(*) FROM dim_geography WHERE NOT is_unknown_county"), 534)
    same("T6 claims in Unknown county", one(con, "SELECT count(*) FROM fact_claims JOIN dim_geography USING (geo_key) WHERE is_unknown_county"), 10_589 + 1)
    same("T6 policies in Unknown county", one(con, "SELECT count(*) FROM fact_policies JOIN dim_geography USING (geo_key) WHERE is_unknown_county"), 5_790 + 52)
    same("T6 code 98/99 claims", one(con, "SELECT count(*) FROM fact_claims WHERE NOT is_counted_claim"), 69_176)

    # 7. Inflation
    same("T7 CPI years 1978-2025, no gaps", one(con, "SELECT count(*) FROM cpi_lookup WHERE year BETWEEN 1978 AND 2025 AND cpi_u_annual_avg > 0"), 48)
    f25 = one(con, f"SELECT factor_to_{BASE_YEAR} FROM cpi_lookup WHERE year = {BASE_YEAR}")
    check("T7 2025 factor", f25 == 1.0, f"{f25} (expected 1.0)")
    for fact, dk, cols in [("fact_claims", "loss_date_key", ["net_building_paid", "net_contents_paid", "net_icc_paid", "total_paid"]),
                           ("fact_policies", "effective_date_key", ["premium", "policy_cost"])]:
        for m in cols:
            bad = one(con, f"""SELECT count(*) FROM {fact} f JOIN dim_date d ON d.date_key = f.{dk} LEFT JOIN cpi_lookup x ON x.year = d.year
                WHERE (f.{m}_2025usd IS NULL) <> (d.year = 2026) OR (d.year = 2025 AND f.{m}_2025usd <> f.{m})
                   OR abs(f.{m}_2025usd::DOUBLE * x.cpi_u_annual_avg::DOUBLE / 321.943 - f.{m}::DOUBLE) > 0.02""")
            same(f"T7 {fact}.{m}_2025usd rows that are wrong", bad, 0)

    # 8. In force: recomputed a different way, from the clean table
    indep = one(con, f"""SELECT count(*) FROM policies WHERE coalesce("cancellationVoidanceReasonCode", '') <> '60'
        AND {IN_FORCE_AS_OF} >= "policyEffectiveDate"
        AND {IN_FORCE_AS_OF} < least("policyTerminationDate", coalesce("cancellationDateOfFloodPolicy", "policyTerminationDate"))""")
    same("T8 policies in force on 2026-09-30", one(con, "SELECT count(*) FROM fact_policies WHERE is_in_force"), indep)
    same("T8 null is_in_force", one(con, "SELECT count(*) FROM fact_policies WHERE is_in_force IS NULL"), 0)
    same("T8 not_cancelled false", one(con, "SELECT count(*) FROM fact_policies WHERE NOT not_cancelled"), 29_990)

    # 9. Sources untouched
    for t, fp in before.items():
        check(f"T9 {t} identical before and after", fingerprint(con, t) == fp, f"{fp[0]:,} rows, fingerprint {fp[1]}")
    kept = con.execute("SELECT field, caveat, applies_from FROM data_caveats WHERE applies_from <> ? ORDER BY ALL", [CAVEAT_TAG]).fetchall()
    check("T9 earlier caveats kept", kept == caveats_before, f"{len(kept)} kept, {len(CAVEATS)} from this step")


def write_report(con):
    g = lambda sql: con.execute(sql).fetchall()
    fmt = lambda v: f"{v:,}" if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) else ("" if v is None else str(v))
    L = ["# 04_model.py report", "", f"Run {date.today()}. All {len(results)} checks passed. Raw and clean tables unchanged.", "",
         "## Tables", "", "| Table | Rows | Columns |", "|---|---|---|"]
    L += [f"| {t} | {one(con, f'SELECT count(*) FROM {t}'):,} | {len(columns(con, t))} |" for t in EXPORTS]
    for title, header, sql in [
        ("Nominal and 2025 dollars by state (claims)", ["State", "Claims", "Total paid", "Total paid, 2025 dollars (excludes 2026 losses)"],
         "SELECT state, count(*), sum(total_paid), sum(total_paid_2025usd) FROM fact_claims JOIN dim_geography USING (geo_key) GROUP BY 1 ORDER BY 3 DESC"),
        ("Alabama, 2009-2025 (R8)", ["Measure", "Nominal", "2025 dollars"],
         """SELECT 'Claims paid', sum(total_paid), sum(total_paid_2025usd) FROM fact_claims JOIN dim_geography USING (geo_key) JOIN dim_date ON date_key = loss_date_key
            WHERE state = 'AL' AND in_policy_era AND year <= 2025
            UNION ALL SELECT 'Premium', sum(premium), sum(premium_2025usd) FROM fact_policies JOIN dim_date ON date_key = effective_date_key WHERE year <= 2025"""),
        ("Policies in force, 2026-09-30", ["In force", "Policy rows", "policyCount"],
         "SELECT is_in_force, count(*), sum(policy_count) FROM fact_policies GROUP BY 1 ORDER BY 1 DESC"),
        ("Generic event names (span more than one year of loss, named storms exempt)", ["Event", "Years", "Claims"],
         "SELECT event_name, min(event_year) || '-' || max(event_year), count(*) FROM fact_claims JOIN dim_event USING (event_key) WHERE is_generic GROUP BY 1 ORDER BY 3 DESC"),
        ("Data caveats", ["Field", "Caveat", "Applies from"], "SELECT field, caveat, applies_from FROM data_caveats"),
    ]:
        L += ["", f"## {title}", "", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        L += ["| " + " | ".join(fmt(v) for v in r) + " |" for r in g(sql)]
    L += ["", "## Tests", "", "| Check | Result | Detail |", "|---|---|---|"]
    L += [f"| {n} | {'PASS' if ok else 'FAIL'} | {d} |" for n, ok, d in results]
    REPORT.write_text("\n".join(L) + "\n", encoding="utf-8")


def main():
    con = duckdb.connect(str(DB))
    con.execute("SET TimeZone = 'UTC'")
    before = {t: fingerprint(con, t) for t in ("raw_claims", "raw_policies", "claims", "policies", "anomaly_types", "record_anomalies")}
    caveats_before = con.execute("SELECT field, caveat, applies_from FROM data_caveats WHERE applies_from <> ? ORDER BY ALL", [CAVEAT_TAG]).fetchall()
    con.execute("BEGIN")
    try:
        print("Building star schema...", flush=True)
        build(con)
        run_tests(con, before, caveats_before)
    except Exception:
        con.execute("ROLLBACK")
        raise
    if failures:
        con.execute("ROLLBACK")
        print(f"\nSTOPPED: {len(failures)} of {len(results)} checks failed. Nothing was saved.")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    con.execute("COMMIT")

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for t in EXPORTS:
        out = MODEL_DIR / f"{t}.parquet"
        con.execute(f"COPY {t} TO '{out}' (FORMAT parquet)")
        a, b = one(con, f"SELECT count(*) FROM {t}"), one(con, f"SELECT count(*) FROM '{out}'")
        if a != b:
            print(f"STOPPED: {out.name} has {b:,} rows, table has {a:,}")
            sys.exit(1)
        print(f"Exported {out.name}: {b:,} rows")
    write_report(con)
    con.close()
    print(f"\nAll {len(results)} checks passed. Report: {REPORT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
