# 04_model.py report

Run 2026-11-30. All 95 checks passed. Raw and clean tables unchanged.

## Tables

| Table | Rows | Columns |
|---|---|---|
| fact_claims | 1,440,082 | 21 |
| fact_policies | 692,868 | 20 |
| dim_date | 18,262 | 8 |
| dim_geography | 539 | 5 |
| dim_flood_zone | 68 | 3 |
| dim_occupancy | 15 | 5 |
| dim_event | 146 | 5 |
| dim_cause | 18 | 3 |
| dim_anomaly_type | 14 | 3 |
| bridge_record_anomaly | 1,721,940 | 3 |
| cpi_lookup | 48 | 3 |
| data_caveats | 21 | 3 |

## Nominal and 2025 dollars by state (claims)

| State | Claims | Total paid | Total paid, 2025 dollars (excludes 2026 losses) |
|---|---|---|---|
| LA | 485,780 | 20,963,084,778.12 | 34,155,148,176.11 |
| FL | 450,534 | 19,395,203,728.16 | 24,014,724,153.39 |
| TX | 394,261 | 17,411,182,019.26 | 25,968,350,236.79 |
| MS | 64,610 | 3,137,091,883.81 | 5,305,133,329.79 |
| AL | 44,897 | 1,195,408,175.32 | 2,124,789,655.03 |

## Alabama, 2009-2025 (R8)

| Measure | Nominal | 2025 dollars |
|---|---|---|
| Claims paid | 274,595,137.81 | 352,597,099.20 |
| Premium | 620,192,221.00 | 790,477,250.75 |

## Policies in force, 2026-09-30

| In force | Policy rows | policyCount |
|---|---|---|
| True | 28,206 | 44,090 |
| False | 664,662 | 929,381 |

## Generic event names (span more than one year of loss, named storms exempt)

| Event | Years | Claims |
|---|---|---|
| Flooding | 1978-2002 | 202,871 |
| Torrential rain | 2001-2002 | 5,757 |
| Mid-spring storms | 2011-2014 | 5,605 |
| Early winter storms | 2015-2016 | 334 |

## Data caveats

| Field | Caveat | Applies from |
|---|---|---|
| amountPaidOnBuildingClaim, amountPaidOnContentsClaim, amountPaidOnIncreasedCostOfComplianceClaim | A null gross payment means nothing was paid, not that the payment is unknown. | All years |
| nonPaymentReasonBuilding, nonPaymentReasonContents | Some zero-paid claims have no reason and may still be open, mostly from 2020 on. Do not read them as denials. | All years |
| endorsementEffectiveDate | Reported far less often from 2019 on, probably a reporting change. Do not trend it. | 2019 |
| ficoNumber | Empty on losses from 2020 on. FEMA replaced it with eventDesignationNumber in June 2020. | 2020 |
| foundationType | Code 0 isn't in FEMA's list. Treat as not reported. | All years |
| id | There is no property or policy identifier. Claims cannot be linked to individual policies; compare totals only. | All years |
| All dollar fields | Dollars are nominal (not adjusted for inflation). 1978 and 2026 dollars are not comparable. | All years |
| All dollar fields | The inflation-adjusted column added in step 04 will use CPI consumer prices in 2025 dollars. | Step 04 |
| cancellationDateOfFloodPolicy | Cancelled policies are not full-year coverage. not_cancelled is false for them and for code 60. It does not mean in force: a policy can be not cancelled and already ended. In-force status is computed from dates in step 04. | All years |
| firm_status (claims) | Both FIRM flags false means Unknown, not Pre-FIRM or Post-FIRM. Both true contradicts, so it is Unknown too. | All years |
| firm_status (policies) | FEMA says preFIRMConstructionIndicator is misnamed and means eligible for a pre-FIRM subsidy. Pre-FIRM here means subsidy-eligible. It must never be compared with claims firm_status. | All years |
| *_2025usd columns | Adjusted to 2025 dollars: nominal x (2025 CPI-U / CPI-U of the record's year). CPI-U is the BLS annual average, all items, U.S. city average, not seasonally adjusted (series CUUR0000SA0). Claims use the year of loss; policies use the effective year. Nominal columns are kept. | Model (step 04) |
| *_2025usd columns | Null for 2026 losses and policies, because BLS has not published a 2026 annual average. Do not read null as zero. | Model (step 04) |
| *_2025usd columns | CPI for the year of loss slightly overstates claims paid in later years. CPI-U measures consumer prices, not building costs. | Model (step 04) |
| cpi_lookup 2025 | The 2025 average covers 11 months: BLS has no October 2025 value. | Model (step 04) |
| is_in_force | As of 2026-09-30, the last date with complete policy starts in this data. True when the policy started on or before that date, ends after it, was not voided (code 60) and was not cancelled by it. It is not the status on any other date. | Model (step 04) |
| dim_geography | When a county is missing or disagrees with the state, the record uses the state's Unknown county row. Policies have no county field, so theirs comes from the first 5 digits of censusGeoid. | Model (step 04) |
| dim_event.is_generic | True only when a name spans more than one year of loss, computed from the data. Every other name identifies one event by name and year, so Mid-summer severe storms 2016 is a real event. Why: in the 2026-11 data, 15 of the 19 descriptive names (such as Heavy rains) appear in only one year. Exception: names that start with Tropical Storm or Hurricane are never generic, because storm names are reused (Allison in 1989 and 2001) and name plus year is still one storm. Always group by name and year. | Model (step 04) |
| dim_event.event_name_normalized | Lower-cased event name, for grouping spellings that differ only in capitalization (Spring Storm 2009, Spring storm 2015). event_name is FEMA's spelling, unchanged. Group by it with event_year; events are never merged across years. | Model (step 04) |
| dim_event No event recorded | Claims with no FEMA event name share one row (event_key 0). They are not one event. | Model (step 04) |
| fact_claims, fact_policies | Claims and policies have no shared id. Compare them only as totals by shared dimensions, never row by row. | Model (step 04) |

## Tests

| Check | Result | Detail |
|---|---|---|
| T1 fact_claims rows equal clean claims | PASS | 1,440,082 |
| T1 fact_claims.claim_id distinct | PASS | 1,440,082 (expected 1,440,082) |
| T1 clean claims ids missing from fact_claims | PASS | 0 (expected 0) |
| T1 fact_policies rows equal clean policies | PASS | 692,868 |
| T1 fact_policies.policy_id distinct | PASS | 692,868 (expected 692,868) |
| T1 clean policies ids missing from fact_policies | PASS | 0 (expected 0) |
| T2 dim_date.date_key duplicate or null keys | PASS | 0 (expected 0) |
| T2 dim_geography.geo_key duplicate or null keys | PASS | 0 (expected 0) |
| T2 dim_flood_zone.flood_zone_key duplicate or null keys | PASS | 0 (expected 0) |
| T2 dim_occupancy.occupancy_key duplicate or null keys | PASS | 0 (expected 0) |
| T2 dim_event.event_key duplicate or null keys | PASS | 0 (expected 0) |
| T2 dim_cause.cause_key duplicate or null keys | PASS | 0 (expected 0) |
| T2 dim_anomaly_type.anomaly_code duplicate or null keys | PASS | 0 (expected 0) |
| T2 fact_claims.loss_date_key rows not matching exactly one dim_date | PASS | 0 (expected 0) |
| T2 fact_claims.geo_key rows not matching exactly one dim_geography | PASS | 0 (expected 0) |
| T2 fact_claims.flood_zone_key rows not matching exactly one dim_flood_zone | PASS | 0 (expected 0) |
| T2 fact_claims.occupancy_key rows not matching exactly one dim_occupancy | PASS | 0 (expected 0) |
| T2 fact_claims.event_key rows not matching exactly one dim_event | PASS | 0 (expected 0) |
| T2 fact_claims.cause_key rows not matching exactly one dim_cause | PASS | 0 (expected 0) |
| T2 fact_policies.effective_date_key rows not matching exactly one dim_date | PASS | 0 (expected 0) |
| T2 fact_policies.termination_date_key rows not matching exactly one dim_date | PASS | 0 (expected 0) |
| T2 fact_policies.geo_key rows not matching exactly one dim_geography | PASS | 0 (expected 0) |
| T2 fact_policies.flood_zone_key rows not matching exactly one dim_flood_zone | PASS | 0 (expected 0) |
| T2 fact_policies.occupancy_key rows not matching exactly one dim_occupancy | PASS | 0 (expected 0) |
| T3 net paid total | PASS | 62,101,970,584.67 (03: 62,101,970,584.67) |
| T3 premium total | PASS | 653,226,370.00 (03: 653,226,370.00) |
| T3 fact_claims.net_building_paid rows that differ from clean | PASS | 0 (expected 0) |
| T3 fact_claims.net_contents_paid rows that differ from clean | PASS | 0 (expected 0) |
| T3 fact_claims.net_icc_paid rows that differ from clean | PASS | 0 (expected 0) |
| T3 fact_policies.premium rows that differ from clean | PASS | 0 (expected 0) |
| T3 fact_policies.policy_cost rows that differ from clean | PASS | 0 (expected 0) |
| T3 fact_policies.policy_count rows that differ from clean | PASS | 0 (expected 0) |
| T3 fact_policies.building_coverage rows that differ from clean | PASS | 0 (expected 0) |
| T3 fact_policies.contents_coverage rows that differ from clean | PASS | 0 (expected 0) |
| T3 states whose claim count or paid differs through dim_geography | PASS | 0 (expected 0) |
| T3 premium through dim_geography, AL | PASS | 653,226,370.00 (expected 653,226,370.00) |
| T4 orphan fact_claims.loss_date_key | PASS | 0 (expected 0) |
| T4 orphan fact_claims.geo_key | PASS | 0 (expected 0) |
| T4 orphan fact_claims.flood_zone_key | PASS | 0 (expected 0) |
| T4 orphan fact_claims.occupancy_key | PASS | 0 (expected 0) |
| T4 orphan fact_claims.event_key | PASS | 0 (expected 0) |
| T4 orphan fact_claims.cause_key | PASS | 0 (expected 0) |
| T4 orphan fact_policies.effective_date_key | PASS | 0 (expected 0) |
| T4 orphan fact_policies.termination_date_key | PASS | 0 (expected 0) |
| T4 orphan fact_policies.geo_key | PASS | 0 (expected 0) |
| T4 orphan fact_policies.flood_zone_key | PASS | 0 (expected 0) |
| T4 orphan fact_policies.occupancy_key | PASS | 0 (expected 0) |
| T4 orphan bridge records, claims | PASS | 0 (expected 0) |
| T4 orphan bridge records, policies | PASS | 0 (expected 0) |
| T4 orphan bridge anomaly codes | PASS | 0 (expected 0) |
| T4 bridge rows for any other table | PASS | 0 (expected 0) |
| T5 bridge rows equal record_anomalies | PASS | 1,721,940 (expected 1,721,940) |
| T5 bridge rows that differ from record_anomalies | PASS | 0 (expected 0) |
| T5 anomaly types | PASS | 14 (expected 14) |
| T6 claims whose zone or occupancy group differs from clean | PASS | 0 (expected 0) |
| T6 policies whose zone or occupancy group differs from clean | PASS | 0 (expected 0) |
| T6 occupancy codes without a label | PASS | 0 (expected 0) |
| T6 claims with cause Unknown | PASS | 24,412 (expected 24,412) |
| T6 claims whose event name or year differs | PASS | 0 (expected 0) |
| T6 event names whose is_generic disagrees with the years in clean claims | PASS | 0 (expected 0) |
| T6 flag covers exactly the four expected names | PASS | Early winter storms, Flooding, Mid-spring storms, Torrential rain |
| T6 named storms flagged generic | PASS | 0 (expected 0) |
| T6 Tropical Storm Allison stays two events | PASS | 2 (expected 2) |
| T6 Mid-summer severe storms 2016 is one real event | PASS | 1 (expected 1) |
| T6 duplicate event name + year | PASS | 0 (expected 0) |
| T6 events equal distinct name + year in clean claims, plus the no-event row | PASS | 146 (expected 146) |
| T6 normalized names that differ from lower(event_name) | PASS | 0 (expected 0) |
| T6 'spring storm' stays two events | PASS | 2 (expected 2) |
| T6 claims in the no-event row | PASS | 246,937 (expected 246,937) |
| T6 generic 'Flooding' claims | PASS | 202,871 (expected 202,871) |
| T6 claims whose loss date differs | PASS | 0 (expected 0) |
| T6 policies whose dates differ | PASS | 0 (expected 0) |
| T6 gaps in dim_date | PASS | 0 (expected 0) |
| T6 counties | PASS | 534 (expected 534) |
| T6 claims in Unknown county | PASS | 10,590 (expected 10,590) |
| T6 policies in Unknown county | PASS | 5,842 (expected 5,842) |
| T6 code 98/99 claims | PASS | 69,176 (expected 69,176) |
| T7 CPI years 1978-2025, no gaps | PASS | 48 (expected 48) |
| T7 2025 factor | PASS | 1.0 (expected 1.0) |
| T7 fact_claims.net_building_paid_2025usd rows that are wrong | PASS | 0 (expected 0) |
| T7 fact_claims.net_contents_paid_2025usd rows that are wrong | PASS | 0 (expected 0) |
| T7 fact_claims.net_icc_paid_2025usd rows that are wrong | PASS | 0 (expected 0) |
| T7 fact_claims.total_paid_2025usd rows that are wrong | PASS | 0 (expected 0) |
| T7 fact_policies.premium_2025usd rows that are wrong | PASS | 0 (expected 0) |
| T7 fact_policies.policy_cost_2025usd rows that are wrong | PASS | 0 (expected 0) |
| T8 policies in force on 2026-09-30 | PASS | 28,206 (expected 28,206) |
| T8 null is_in_force | PASS | 0 (expected 0) |
| T8 not_cancelled false | PASS | 29,990 (expected 29,990) |
| T9 raw_claims identical before and after | PASS | 1,440,082 rows, fingerprint 8779810119046544327 |
| T9 raw_policies identical before and after | PASS | 692,868 rows, fingerprint 7436285213032532465 |
| T9 claims identical before and after | PASS | 1,440,082 rows, fingerprint 16786879078209914105 |
| T9 policies identical before and after | PASS | 692,868 rows, fingerprint 2774369792567305440 |
| T9 anomaly_types identical before and after | PASS | 14 rows, fingerprint 7067269230049293782 |
| T9 record_anomalies identical before and after | PASS | 1,721,940 rows, fingerprint 6544225842677323521 |
| T9 earlier caveats kept | PASS | 11 kept, 10 from this step |
