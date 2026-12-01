"""Build clean `claims` and `policies` tables beside the raw ones (Step 1).

Source of truth: the "NFIP data cleanup plan" Claude Doc, sections A-D and
"Build and tests". Rule codes below (A1, B6, C10...) refer to that doc.

- Raw tables are never written (R1).
- Everything is built and tested inside one transaction. If any test fails the
  script rolls back, prints what failed and exits 1, leaving the database as it was.
- Expected row counts are pinned to the 2026-11 download. After a newer download
  they should fail: review the new counts before updating them.
"""

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "nfip.duckdb"
CLEAN_DIR = ROOT / "data" / "clean"
REPORT = ROOT / "docs" / "03_clean_report.md"

# Pinned facts from the plan ------------------------------------------------
ROWS = {"claims": 1_440_082, "policies": 692_868}
NET_PAID = Decimal("62101970584.67")
PREMIUM = Decimal("653226370")
SNAPSHOT = "DATE '2026-11-16'"

# Recognised FEMA flood zones (data dictionary). Anything else is Unknown (C6).
ZONE_A = r"A|AE|A99|AH|AHB|AO|AOB|AR|ARA|ARE|ARH|ARO|A(0[1-9]|[12][0-9]|30)"
ZONE_V = r"V|VE|V(0[1-9]|[12][0-9]|30)"

PAID = '(r."netBuildingPaymentAmount" + r."netContentsPaymentAmount" + r."netIccPaymentAmount")'
FIPS = """(CASE r.state WHEN 'AL' THEN '01' WHEN 'FL' THEN '12' WHEN 'LA' THEN '22'
          WHEN 'MS' THEN '28' WHEN 'TX' THEN '48' END)"""

# Occupancy: built from FEMA's definitions. New (11-19) codes with no clean
# legacy match keep a group of their own rather than a guess (A10).
OCCUPANCY = """CASE
    WHEN r."occupancyType" IN (1, 11) THEN 'Single-family'
    WHEN r."occupancyType" IN (2, 12) THEN '2-4 unit residential'
    WHEN r."occupancyType" IN (3, 13) THEN '5+ unit residential'
    WHEN r."occupancyType" = 14 THEN 'Residential mobile home'
    WHEN r."occupancyType" = 15 THEN 'Residential condo association'
    WHEN r."occupancyType" = 16 THEN 'Residential unit in multi-unit building'
    WHEN r."occupancyType" IN (4, 6, 17, 18, 19) THEN 'Non-residential'
    ELSE 'Unknown' END"""

ZONE_GROUP = f"""CASE
    WHEN regexp_full_match(r."ratedFloodZone", '{ZONE_A}|{ZONE_V}') THEN 'High-risk (A/V)'
    WHEN r."ratedFloodZone" IN ('B', 'C', 'X') THEN 'Moderate/low (B/C/X)'
    WHEN r."ratedFloodZone" = 'D' THEN 'Undetermined (D)'
    ELSE 'Unknown' END"""


def firm_status(pre, post):
    """C14. Both false, or contradictory (both true), is Unknown."""
    return f"""CASE WHEN r."{pre}" AND NOT r."{post}" THEN 'Pre-FIRM'
                    WHEN r."{post}" AND NOT r."{pre}" THEN 'Post-FIRM'
                    ELSE 'Unknown' END"""


# Section B: (rule, field, flag column, condition on raw), as SQL over alias r.
def d(col):
    return f"(r.\"{col}\" AT TIME ZONE 'UTC')::DATE"


NULLS = {
    "claims": [
        ("B1", "originalConstructionDate", "construction_date_is_placeholder",
         f"{d('originalConstructionDate')} < DATE '1800-01-01'", 142_388),
        ("B2", "originalNBDate", "nb_date_is_placeholder",
         f"{d('originalNBDate')} < DATE '1968-01-01'", 38),
        ("B3", "mostRecentPaymentDate", "payment_date_is_placeholder",
         f"year({d('mostRecentPaymentDate')}) = 1900", 40),
        ("B4", "mostRecentPaymentDate", "payment_date_is_after_snapshot",
         f"{d('mostRecentPaymentDate')} > {SNAPSHOT}", 2),
        ("B6", "baseFloodElevation", "base_flood_elevation_is_placeholder",
         'r."baseFloodElevation" >= 9000 OR r."baseFloodElevation" <= -99', 2_503),
        ("B6", "lowestAdjacentGrade", "lowest_adjacent_grade_is_placeholder",
         'abs(r."lowestAdjacentGrade") >= 9000', 162),
        ("B6", "lowestFloorElevation", "lowest_floor_elevation_is_placeholder",
         'abs(r."lowestFloorElevation") >= 9000', 1_002),
        ("B7", "interiorWaterDepth", "interior_water_depth_is_placeholder",
         'r."interiorWaterDepth" = 999', 3_153),
        ("B7", "exteriorWaterDepth", "exterior_water_depth_is_placeholder",
         'r."exteriorWaterDepth" = 999', 2_588),
    ],
    "policies": [
        ("B1", "originalConstructionDate", "construction_date_is_placeholder",
         f"{d('originalConstructionDate')} < DATE '1800-01-01'", 936),
        ("B5", "propertyPurchaseDate", "purchase_date_is_placeholder",
         f"year({d('propertyPurchaseDate')}) < 1800 OR year({d('propertyPurchaseDate')}) > 2026", 71),
        ("B6", "baseFloodElevation", "base_flood_elevation_is_placeholder",
         'abs(r."baseFloodElevation") >= 9000', 2_979),
        ("B6", "lowestAdjacentGrade", "lowest_adjacent_grade_is_placeholder",
         'abs(r."lowestAdjacentGrade") >= 9000', 177),
        ("B6", "lowestFloorElevation", "lowest_floor_elevation_is_placeholder",
         'abs(r."lowestFloorElevation") >= 9000', 1_731),
    ],
}

# New derived columns per table, appended after FEMA's own columns.
DERIVED = {
    "claims": [
        ("zip_plus4", "nullif(split_part(r.\"reportedZipCode\", '-', 2), '')"),              # A7
        ("flood_zone_group", ZONE_GROUP),                                                    # A9, C6
        ("occupancy_group", OCCUPANCY),                                                      # A10
        ("firm_status", firm_status("preFirmIndicator", "postFIRMConstructionIndicator")),   # C14
        ("is_counted_claim", """NOT (coalesce(r."nonPaymentReasonBuilding" IN ('98','99'), false)
                                  OR coalesce(r."nonPaymentReasonContents" IN ('98','99'), false))"""),  # C1, D2
        ("in_policy_era", f"{d('dateOfLoss')} >= DATE '2009-01-01'"),                        # R8
        ("geoid_state_conflict", f'coalesce(left(r."censusGeoid", 2) <> {FIPS}, false)'),    # C11
        ("geoid_county_conflict", 'coalesce(left(r."censusGeoid", 5) <> r."countyCode", false)'),
        ("community_state_conflict", f'coalesce(left(r."nfipRatedCommunityNumber", 2) <> {FIPS}, false)'),
        ("building_value_is_extreme", 'coalesce(r."buildingPropertyValue" >= 1000000000, false)'),       # C12
        ("cause_code_is_undefined",
         "coalesce(r.\"causeOfDamage\" IN ('5','6','@','N','Z'), false)"),                   # C13
    ],
    "policies": [
        ("zip_plus4", "nullif(split_part(r.\"reportedZipCode\", '-', 2), '')"),              # A7
        ("flood_zone_group", ZONE_GROUP),
        ("occupancy_group", OCCUPANCY),
        ("firm_status", firm_status("preFIRMConstructionIndicator", "postFIRMConstructionIndicator")),
        ("is_voided_before_start", "coalesce(r.\"cancellationVoidanceReasonCode\" = '60', false)"),      # C4
        ("not_cancelled", """coalesce(r."cancellationVoidanceReasonCode" <> '60', true)
                           AND r."cancellationDateOfFloodPolicy" IS NULL"""),
        ("in_policy_era", f"{d('policyEffectiveDate')} >= DATE '2009-01-01'"),
    ],
}

# Anomalies: (code, table, short name, plain-English explanation, condition on raw r, expected rows).
# C7 is computed separately. Conditions run on raw values, so counts match the plan.
ANOMALIES = [
    ("C2", "claims", "Negative net payment",
     "Net payments are sometimes negative because FEMA reissued a check or recovered money already paid.",
     f"{PAID} < 0", 74),
    ("C3", "policies", "Negative policy cost or premium",
     "A negative premium is a refund, according to FEMA.",
     '(r."policyCost" < 0 OR r."totalInsurancePremiumOfThePolicy" < 0)', 3),
    ("C8A", "claims", "Payment dated before the loss",
     "The latest payment date is earlier than the flood. One of the two dates is wrong, and we can't tell which.",
     f"{d('mostRecentPaymentDate')} < {d('dateOfLoss')}", 368),
    ("C8B", "claims", "Claim opened before the loss",
     "The claim was opened before the recorded flood date. One of the two dates is wrong, and we can't tell which.",
     f"{d('openDate')} < {d('dateOfLoss')}", 1_779),
    ("C8C", "claims", "Building built after the loss",
     "The construction date is later than the flood. One of the dates is wrong, or the building was replaced; we can't tell which.",
     f"{d('originalConstructionDate')} > {d('dateOfLoss')}", 5_566),
    ("C8D", "claims", "First policy dated after the loss",
     "The first policy date is later than the flood. One of the two dates is wrong, and we can't tell which.",
     f"{d('originalNBDate')} > {d('dateOfLoss')}", 23_740),
    ("C9A", "policies", "First policy dated after this policy started",
     "The original policy date is later than this policy's start. One of the two dates is wrong, and we can't tell which.",
     f"{d('originalNBDate')} > {d('policyEffectiveDate')}", 17_959),
    ("C9B", "policies", "Cancelled before it started",
     "The cancellation date is earlier than the policy's start. The policy may have been voided, or a date is wrong.",
     f"{d('cancellationDateOfFloodPolicy')} < {d('policyEffectiveDate')}", 530),
    ("C9C", "policies", "Ends on or before it starts",
     "The termination date is on or before the start date, so the policy has no coverage period. A date is wrong.",
     f"{d('policyTerminationDate')} <= {d('policyEffectiveDate')}", 12),
    ("C10A", "claims", "Water depth is exactly 99",
     "99 appears far more often than nearby depths, so it may be a placeholder or a capped value.",
     'r."waterDepth" = 99', 8_972),
    ("C10B", "claims", "Extreme water depth",
     "The depth is -90 or lower, or 360 (30 feet) or higher. It may use the wrong unit or be a typing error.",
     '(r."waterDepth" <= -90 OR r."waterDepth" >= 360)', None),
    ("D_NO_REASON", "claims", "Paid nothing, no reason given",
     "The claim has zero net payment and no building or contents denial reason. It may still be open.",
     f'{PAID} = 0 AND r."nonPaymentReasonBuilding" IS NULL AND r."nonPaymentReasonContents" IS NULL', 5_353),
    ("D_FOUNDATION_0", "claims", "Foundation type not reported",
     "Foundation type 0 isn't in FEMA's list of codes. Treat it as not reported.",
     "r.\"foundationType\" = '0'", 1_300_543),
    ("D_FOUNDATION_0", "policies", None, None, "r.\"foundationType\" = '0'", 335_958),
]
C7_TEXT = ("C7", "Possible duplicate",
           "Every field except the record id matches another record. FEMA removes addresses, so these may be "
           "separate units in one building rather than duplicates. Never removed.")

CAVEATS = [
    ("amountPaidOnBuildingClaim, amountPaidOnContentsClaim, amountPaidOnIncreasedCostOfComplianceClaim",
     "A null gross payment means nothing was paid, not that the payment is unknown.", "All years"),
    ("nonPaymentReasonBuilding, nonPaymentReasonContents",
     "Some zero-paid claims have no reason and may still be open, mostly from 2020 on. Do not read them as denials.",
     "All years"),
    ("endorsementEffectiveDate",
     "Reported far less often from 2019 on, probably a reporting change. Do not trend it.", "2019"),
    ("ficoNumber", "Empty on losses from 2020 on. FEMA replaced it with eventDesignationNumber in June 2020.", "2020"),
    ("foundationType", "Code 0 isn't in FEMA's list. Treat as not reported.", "All years"),
    ("id", "There is no property or policy identifier. Claims cannot be linked to individual policies; compare totals only.",
     "All years"),
    ("All dollar fields", "Dollars are nominal (not adjusted for inflation). 1978 and 2026 dollars are not comparable.",
     "All years"),
    ("All dollar fields", "The inflation-adjusted column added in step 04 will use CPI consumer prices in 2025 dollars.",
     "Step 04"),
    ("cancellationDateOfFloodPolicy",
     "Cancelled policies are not full-year coverage. not_cancelled is false for them and for code 60. It does not mean "
     "in force: a policy can be not cancelled and already ended. In-force status is computed from dates in step 04.", "All years"),
    ("firm_status (claims)",
     "Both FIRM flags false means Unknown, not Pre-FIRM or Post-FIRM. Both true contradicts, so it is Unknown too.",
     "All years"),
    ("firm_status (policies)",
     "FEMA says preFIRMConstructionIndicator is misnamed and means eligible for a pre-FIRM subsidy. Pre-FIRM here means "
     "subsidy-eligible. It must never be compared with claims firm_status.", "All years"),
]

failures = []
results = []


def check(name, ok, detail):
    results.append((name, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)
    if not ok:
        failures.append(f"{name}: {detail}")


def build_select(con, table):
    """SELECT that turns raw_<table> r into the clean table, column by column."""
    null_rules = {}
    for _, field, _, cond, _ in NULLS[table]:
        null_rules.setdefault(field, []).append(f"coalesce({cond}, false)")
    out = []
    for name, typ in columns(con, f"raw_{table}"):
        if name == "reportedCity":  # A8
            continue
        col = f'r."{name}"'
        if typ.startswith("TIMESTAMP"):
            expr = d(name)  # A1
        elif typ == "HUGEINT":
            expr = f"{col}::BIGINT"  # A2
        elif typ == "VARCHAR":
            expr = f"nullif({col}, '')"  # A6
            if name == "reportedZipCode":
                expr = f"nullif(left({col}, 5), '')"  # A7
            elif table == "policies" and name == "censusGeoid":
                expr = f"CASE WHEN length({col}) = 11 THEN lpad({col}, 12, '0') ELSE {expr} END"  # A3
            elif table == "policies" and name == "nfipRatedCommunityNumber":
                expr = f"CASE WHEN length({col}) = 5 THEN lpad({col}, 6, '0') ELSE {expr} END"  # A4
            elif table == "policies" and name == "cancellationVoidanceReasonCode":
                expr = f"CASE WHEN regexp_full_match({col}, '[0-9]') THEN '0' || {col} ELSE {expr} END"  # A5
        else:
            expr = col
        if name in null_rules:  # section B
            expr = f"CASE WHEN {' OR '.join(null_rules[name])} THEN NULL ELSE {expr} END"
        out.append(f'{expr} AS "{name}"')
    out += [f"coalesce({cond}, false) AS {flag}" for _, _, flag, cond, _ in NULLS[table]]
    out += [f"{expr} AS {name}" for name, expr in DERIVED[table]]
    return f"SELECT {', '.join(out)} FROM raw_{table} r"


def columns(con, table):
    return con.execute("SELECT column_name, data_type FROM information_schema.columns "
                       "WHERE table_name = ? ORDER BY ordinal_position", [table]).fetchall()


def one(con, sql):
    return con.execute(sql).fetchone()[0]


def fingerprint(con, table):
    return con.execute(f"SELECT count(*), bit_xor(hash(t)), sum(hash(t)::HUGEINT) FROM {table} t").fetchone()


def build(con):
    for table in ("claims", "policies"):
        con.execute(f"CREATE OR REPLACE TABLE {table} AS {build_select(con, table)}")

    con.execute("CREATE OR REPLACE TABLE anomaly_types (anomaly_code VARCHAR PRIMARY KEY, name VARCHAR, explanation VARCHAR)")
    for code, _, name, text, _, _ in ANOMALIES:
        if name:
            con.execute("INSERT INTO anomaly_types VALUES (?, ?, ?)", [code, name, text])
    con.execute("INSERT INTO anomaly_types VALUES (?, ?, ?)", list(C7_TEXT))

    con.execute("CREATE OR REPLACE TABLE record_anomalies (record_table VARCHAR, record_id BIGINT, anomaly_code VARCHAR)")
    for code, table, _, _, cond, _ in ANOMALIES:
        con.execute(f"INSERT INTO record_anomalies SELECT '{table}', r.id, '{code}' FROM raw_{table} r WHERE {cond}")
    for table in ("claims", "policies"):
        skip = {"id"} | ({"asOfDate"} if table == "policies" else set())
        cols = ", ".join(f'"{n}"' for n, _ in columns(con, f"raw_{table}") if n not in skip)
        # Hash first to find candidates cheaply, then compare every column exactly.
        con.execute(f"""
            INSERT INTO record_anomalies
            WITH h AS (SELECT id, hash(ROW({cols})) AS h FROM raw_{table}),
                 cand AS (SELECT id FROM h WHERE h IN (SELECT h FROM h GROUP BY h HAVING count(*) > 1)),
                 g AS (SELECT id, count(*) OVER (PARTITION BY {cols}) AS n FROM raw_{table} WHERE id IN (SELECT id FROM cand))
            SELECT '{table}', id, 'C7' FROM g WHERE n > 1""")

    con.execute("CREATE OR REPLACE TABLE data_caveats (field VARCHAR, caveat VARCHAR, applies_from VARCHAR)")
    con.executemany("INSERT INTO data_caveats VALUES (?, ?, ?)", CAVEATS)


def run_tests(con, raw_before):
    print("\nTests", flush=True)
    paid = '("netBuildingPaymentAmount" + "netContentsPaymentAmount" + "netIccPaymentAmount")'

    # 1
    for t, n in ROWS.items():
        got = one(con, f"SELECT count(*) FROM {t}")
        check(f"T1 row count, {t}", got == n, f"{got:,} (expected {n:,})")
    # 2
    for t in ROWS:
        dup = one(con, f"SELECT count(*) - count(DISTINCT id) FROM {t}")
        missing = one(con, f"SELECT count(*) FROM raw_{t} r WHERE NOT EXISTS (SELECT 1 FROM {t} c WHERE c.id = r.id)")
        extra = one(con, f"SELECT count(*) FROM {t} c WHERE NOT EXISTS (SELECT 1 FROM raw_{t} r WHERE r.id = c.id)")
        check(f"T2 ids, {t}", dup == missing == extra == 0, f"{dup} duplicate, {missing} missing, {extra} unexpected")
    # 3
    q = f"SELECT sum({paid}::DECIMAL(18,2))::DECIMAL(38,2) FROM "
    raw_paid, clean_paid = one(con, q + "raw_claims"), one(con, q + "claims")
    check("T3 net paid total", raw_paid == clean_paid == NET_PAID, f"raw {raw_paid:,}, clean {clean_paid:,}, plan {NET_PAID:,}")
    q = 'SELECT sum("totalInsurancePremiumOfThePolicy"::DECIMAL(18,2))::DECIMAL(38,2) FROM '
    raw_prem, clean_prem = one(con, q + "raw_policies"), one(con, q + "policies")
    check("T3 premium total", raw_prem == clean_prem == PREMIUM, f"raw {raw_prem:,}, clean {clean_prem:,}, plan {PREMIUM:,}")
    # 4
    bad = one(con, 'SELECT count(*) FROM claims WHERE year("dateOfLoss") IS DISTINCT FROM "yearOfLoss"')
    check("T4 loss year matches FEMA's yearOfLoss", bad == 0, f"{bad:,} mismatches")
    # 5
    bad = one(con, 'SELECT count(*) FROM policies WHERE length("nfipRatedCommunityNumber") = 5')
    check("T5 no 5-character community numbers", bad == 0, f"{bad:,} left")
    bad = one(con, 'SELECT count(*) FROM policies WHERE length("censusGeoid") = 11')
    check("T5 no 11-character GEOIDs", bad == 0, f"{bad:,} left")
    text = [n for n, t in columns(con, "policies") if t == "VARCHAR"]
    bad = one(con, "SELECT " + " + ".join(f"count(*) FILTER (trim(\"{n}\") = '')" for n in text) + " FROM policies")
    check("T5 no blank text in policies", bad == 0, f"{bad:,} blank values in {len(text)} text columns")
    # 6
    bad = one(con, f"""SELECT count(*) FROM claims WHERE "originalConstructionDate" < DATE '1800-01-01'
        OR "originalNBDate" < DATE '1968-01-01' OR year("mostRecentPaymentDate") = 1900
        OR "mostRecentPaymentDate" > {SNAPSHOT}""")
    check("T6 claims dates inside B1-B4 limits", bad == 0, f"{bad:,} outside")
    bad = one(con, """SELECT count(*) FROM policies WHERE "originalConstructionDate" < DATE '1800-01-01'
        OR "originalNBDate" < DATE '1968-01-01'
        OR year("propertyPurchaseDate") < 1800 OR year("propertyPurchaseDate") > 2026""")
    check("T6 policies dates inside B1, B2, B5 limits", bad == 0, f"{bad:,} outside")

    # 7: measure what actually changed by comparing clean with raw, not by re-running the rule.
    def rule(name, sql, expected):
        got = one(con, sql)
        check(f"T7 {name}", got == expected, f"{got:,} (expected {expected:,})")

    rule("A1 claims moved to the wrong year by Chicago time",
         """SELECT count(*) FROM raw_claims WHERE year(("dateOfLoss" AT TIME ZONE 'America/Chicago')::DATE) <> "yearOfLoss" """, 501)
    for t in ROWS:
        left = sum(1 for _, ty in columns(con, t) if ty.startswith("TIMESTAMP"))
        check(f"T7 A1 all dates are DATE, {t}", left == 0, f"{left} timestamp columns left")
    raw_huge = [(t, n) for t in ROWS for n, ty in columns(con, f"raw_{t}") if ty == "HUGEINT"]
    clean_types = {(t, n): ty for t in ROWS for n, ty in columns(con, t)}
    check("T7 A2 HUGEINT to BIGINT", len(raw_huge) == 9 and all(clean_types[k] == "BIGINT" for k in raw_huge),
          f"{len(raw_huge)} columns (plan 9)")
    join = "FROM policies c JOIN raw_policies r USING (id) WHERE "
    rule("A3 GEOIDs padded", f'SELECT count(*) {join} c."censusGeoid" = \'0\' || r."censusGeoid"', 687_026)
    rule("A4 community numbers padded",
         f'SELECT count(*) {join} c."nfipRatedCommunityNumber" = \'0\' || r."nfipRatedCommunityNumber"', 692_861)
    rule("A4 padded values matching an Alabama community in claims",
         """SELECT count(*) FROM policies WHERE "nfipRatedCommunityNumber" IN
            (SELECT "nfipRatedCommunityNumber" FROM claims WHERE state = 'AL')""", 686_660)
    rule("A5 cancellation codes padded",
         f'SELECT count(*) {join} c."cancellationVoidanceReasonCode" = \'0\' || r."cancellationVoidanceReasonCode"', 5_820)
    rule("A6 blank elevationCertificateIndicator, policies",
         f'SELECT count(*) {join} r."elevationCertificateIndicator" = \'\' AND c."elevationCertificateIndicator" IS NULL', 546_374)
    cjoin = "FROM claims c JOIN raw_claims r USING (id) WHERE "
    rule("A6 blank ZIPs, claims", f'SELECT count(*) {cjoin} r."reportedZipCode" = \'\' AND c."reportedZipCode" IS NULL', 16_463)
    rule("A7 ZIP+4 split, claims",
         f'SELECT count(*) {cjoin} c."reportedZipCode" || \'-\' || c.zip_plus4 = r."reportedZipCode"', 296)
    rule("A7 zip_plus4 filled only on those rows, claims", "SELECT count(*) FROM claims WHERE zip_plus4 IS NOT NULL", 296)
    rule("A7 ZIP+4 split, policies",
         f'SELECT count(*) {join} c."reportedZipCode" || \'-\' || c.zip_plus4 = r."reportedZipCode"', 26)
    rule("A7 zip_plus4 filled only on those rows, policies", "SELECT count(*) FROM policies WHERE zip_plus4 IS NOT NULL", 26)
    for t in ROWS:
        rule(f"A7 ZIPs that are not 5 digits, {t}",
             f"""SELECT count(*) FROM {t} WHERE NOT regexp_full_match("reportedZipCode", '[0-9]{{5}}')""", 0)
    for t in ROWS:
        has = any(n == "reportedCity" for n, _ in columns(con, t))
        check(f"T7 A8 reportedCity dropped, {t}", not has, "absent" if not has else "still present")
    rule("A10 claims using codes 11-19", 'SELECT count(*) FROM claims WHERE "occupancyType" BETWEEN 11 AND 19', 139_539)
    rule("A10 policies using codes 11-19", 'SELECT count(*) FROM policies WHERE "occupancyType" BETWEEN 11 AND 19', 149_057)
    for t in ROWS:
        for code, field, flag, _, n in NULLS[t]:
            got = one(con, f'SELECT count(*) FROM {t} c JOIN raw_{t} r USING (id) WHERE c.{flag} AND r."{field}" IS NOT NULL AND c."{field}" IS NULL')
            flagged = one(con, f"SELECT count(*) FROM {t} WHERE {flag}")
            check(f"T7 {code} {t}.{field} ({flag})", got == flagged == n, f"{got:,} nulled, {flagged:,} flagged (expected {n:,})")
    rule("C1 code 98/99 not counted", "SELECT count(*) FROM claims WHERE NOT is_counted_claim", 69_176)
    rule("C1 of those, positive payment", f"SELECT count(*) FROM claims WHERE NOT is_counted_claim AND {paid} > 0", 5_527)
    rule("C4 voided before start", "SELECT count(*) FROM policies WHERE is_voided_before_start", 1_051)
    rule("D cancelled policies (not_cancelled false)", "SELECT count(*) FROM policies WHERE NOT not_cancelled", 29_990)
    rule("C6 flood zone Unknown, claims", "SELECT count(*) FROM claims WHERE flood_zone_group = 'Unknown'", 36_957)
    rule("C11 GEOID state conflicts", "SELECT count(*) FROM claims WHERE geoid_state_conflict", 195)
    rule("C11 GEOID county conflicts", "SELECT count(*) FROM claims WHERE geoid_county_conflict", 405)
    rule("C11 community conflicts", "SELECT count(*) FROM claims WHERE community_state_conflict", 1_561)
    rule("C12 building value $1B+", "SELECT count(*) FROM claims WHERE building_value_is_extreme", 870)
    rule("C13 undefined cause codes", "SELECT count(*) FROM claims WHERE cause_code_is_undefined", 15)
    rule("C14 both FIRM flags false",
         'SELECT count(*) FROM claims WHERE NOT "preFirmIndicator" AND NOT "postFIRMConstructionIndicator" AND firm_status = \'Unknown\'',
         846_721)
    rule("R8 claims in policy era, AL, 2009-2025", """SELECT count(*) FROM claims WHERE in_policy_era AND state = 'AL' AND "yearOfLoss" <= 2025""", 9_200)
    for code, table, _, _, _, n in ANOMALIES:
        if n is not None:
            rule(f"{code} anomaly, {table}",
                 f"SELECT count(*) FROM record_anomalies WHERE anomaly_code = '{code}' AND record_table = '{table}'", n)
    for table, n in (("claims", 6_305), ("policies", 7_808)):
        skip = {"id"} | ({"asOfDate"} if table == "policies" else set())
        cols = ", ".join(f'"{c}"' for c, _ in columns(con, f"raw_{table}") if c not in skip)
        rule(f"C7 extra rows, {table}", f"""SELECT count(*) - (SELECT count(*) FROM (SELECT 1 FROM raw_{table}
             WHERE id IN (SELECT record_id FROM record_anomalies WHERE anomaly_code = 'C7' AND record_table = '{table}')
             GROUP BY {cols})) FROM record_anomalies WHERE anomaly_code = 'C7' AND record_table = '{table}'""", n)
    # 7b: no column changed except where the plan says so.
    for t in ROWS:
        nulled = {f for _, f, _, _, _ in NULLS[t]}
        rewritten = {"claims": {"reportedZipCode"},
                     "policies": {"reportedZipCode", "censusGeoid", "nfipRatedCommunityNumber", "cancellationVoidanceReasonCode"}}[t]
        parts = []
        for name, typ in columns(con, f"raw_{t}"):
            if name in {"reportedCity"} | rewritten:
                continue
            raw = d(name) if typ.startswith("TIMESTAMP") else f'r."{name}"'
            raw = f"nullif({raw}, '')" if typ == "VARCHAR" else raw
            keep = " AND ".join(f"NOT c.{fl}" for _, f, fl, _, _ in NULLS[t] if f == name) or "true"
            parts.append(f'count(*) FILTER ({keep} AND c."{name}" IS DISTINCT FROM {raw})')
        bad = one(con, f"SELECT {' + '.join(parts)} FROM {t} c JOIN raw_{t} r USING (id)")
        check(f"T7 no unplanned change in {len(parts)} other columns, {t}", bad == 0, f"{bad:,} values differ")
    # Rewritten columns: the only differences (beyond blank to null) are the counted fixes above.
    for t, name, n in (("claims", "reportedZipCode", 296), ("policies", "reportedZipCode", 26), ("policies", "censusGeoid", 687_026),
                       ("policies", "nfipRatedCommunityNumber", 692_861),
                       ("policies", "cancellationVoidanceReasonCode", 5_820)):
        rule(f"total values changed in {t}.{name}",
             f"""SELECT count(*) FROM {t} c JOIN raw_{t} r USING (id)
                 WHERE c."{name}" IS DISTINCT FROM nullif(r."{name}", '')""", n)
    bad = one(con, "SELECT count(*) FROM record_anomalies a LEFT JOIN anomaly_types t USING (anomaly_code) WHERE t.anomaly_code IS NULL")
    check("T7 every anomaly has an explanation", bad == 0, f"{bad} without")
    # 8
    for t in ROWS:
        after = fingerprint(con, f"raw_{t}")
        check(f"T8 raw_{t} identical before and after", after == raw_before[t], f"{after[0]:,} rows, fingerprint {after[1]}")


def write_report(con):
    g = lambda sql: con.execute(sql).fetchall()
    L = [f"# 03_clean.py report", "", f"Run {date.today()}. All {len(results)} checks passed. Raw tables unchanged.", "",
         "## Before and after", "", "| | Before (raw) | After (clean) |", "|---|---|---|"]
    for t in ROWS:
        L.append(f"| {t} rows | {one(con, f'SELECT count(*) FROM raw_{t}'):,} | {one(con, f'SELECT count(*) FROM {t}'):,} |")
        L.append(f"| {t} columns | {len(columns(con, f'raw_{t}'))} | {len(columns(con, t))} |")
    L += ["", "## Tests", "", "| Check | Result | Detail |", "|---|---|---|"]
    L += [f"| {n} | {'PASS' if ok else 'FAIL'} | {det} |" for n, ok, det in results]
    for title, sql in [
        ("Anomalies", "SELECT a.anomaly_code, t.name, a.record_table, count(*) FROM record_anomalies a JOIN anomaly_types t USING (anomaly_code) GROUP BY 1,2,3 ORDER BY 1,3"),
        ("Occupancy group", "SELECT 'claims', occupancy_group, count(*) FROM claims GROUP BY 2 UNION ALL SELECT 'policies', occupancy_group, count(*) FROM policies GROUP BY 2 ORDER BY 1, 3 DESC"),
        ("Flood zone group", "SELECT 'claims', flood_zone_group, count(*) FROM claims GROUP BY 2 UNION ALL SELECT 'policies', flood_zone_group, count(*) FROM policies GROUP BY 2 ORDER BY 1, 3 DESC"),
        ("FIRM status", "SELECT 'claims', firm_status, count(*) FROM claims GROUP BY 2 UNION ALL SELECT 'policies', firm_status, count(*) FROM policies GROUP BY 2 ORDER BY 1, 3 DESC"),
        ("Data caveats", "SELECT field, caveat, applies_from FROM data_caveats"),
    ]:
        rows = g(sql)
        L += ["", f"## {title}", "", "|" + " |" * len(rows[0]), "|" + "---|" * len(rows[0])]
        L += ["| " + " | ".join(f"{v:,}" if isinstance(v, int) else str(v) for v in r) + " |" for r in rows]
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(L) + "\n", encoding="utf-8")


def main():
    con = duckdb.connect(str(DB))
    con.execute("SET TimeZone = 'UTC'")  # R9
    raw_before = {t: fingerprint(con, f"raw_{t}") for t in ROWS}
    con.execute("BEGIN")
    try:
        print("Building clean tables...", flush=True)
        build(con)
        run_tests(con, raw_before)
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

    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    for t in ("claims", "policies", "anomaly_types", "record_anomalies", "data_caveats"):
        out = CLEAN_DIR / f"{t}.parquet"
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
