# 03_clean.py report

Run 2026-11-30. All 83 checks passed. Raw tables unchanged.

## Before and after

| | Before (raw) | After (clean) |
|---|---|---|
| claims rows | 1,440,082 | 1,440,082 |
| claims columns | 84 | 103 |
| policies rows | 692,868 | 692,868 |
| policies columns | 87 | 98 |

## Tests

| Check | Result | Detail |
|---|---|---|
| T1 row count, claims | PASS | 1,440,082 (expected 1,440,082) |
| T1 row count, policies | PASS | 692,868 (expected 692,868) |
| T2 ids, claims | PASS | 0 duplicate, 0 missing, 0 unexpected |
| T2 ids, policies | PASS | 0 duplicate, 0 missing, 0 unexpected |
| T3 net paid total | PASS | raw 62,101,970,584.67, clean 62,101,970,584.67, plan 62,101,970,584.67 |
| T3 premium total | PASS | raw 653,226,370.00, clean 653,226,370.00, plan 653,226,370 |
| T4 loss year matches FEMA's yearOfLoss | PASS | 0 mismatches |
| T5 no 5-character community numbers | PASS | 0 left |
| T5 no 11-character GEOIDs | PASS | 0 left |
| T5 no blank text in policies | PASS | 0 blank values in 27 text columns |
| T6 claims dates inside B1-B4 limits | PASS | 0 outside |
| T6 policies dates inside B1, B2, B5 limits | PASS | 0 outside |
| T7 A1 claims moved to the wrong year by Chicago time | PASS | 501 (expected 501) |
| T7 A1 all dates are DATE, claims | PASS | 0 timestamp columns left |
| T7 A1 all dates are DATE, policies | PASS | 0 timestamp columns left |
| T7 A2 HUGEINT to BIGINT | PASS | 9 columns (plan 9) |
| T7 A3 GEOIDs padded | PASS | 687,026 (expected 687,026) |
| T7 A4 community numbers padded | PASS | 692,861 (expected 692,861) |
| T7 A4 padded values matching an Alabama community in claims | PASS | 686,660 (expected 686,660) |
| T7 A5 cancellation codes padded | PASS | 5,820 (expected 5,820) |
| T7 A6 blank elevationCertificateIndicator, policies | PASS | 546,374 (expected 546,374) |
| T7 A6 blank ZIPs, claims | PASS | 16,463 (expected 16,463) |
| T7 A7 ZIP+4 split, claims | PASS | 296 (expected 296) |
| T7 A7 zip_plus4 filled only on those rows, claims | PASS | 296 (expected 296) |
| T7 A7 ZIP+4 split, policies | PASS | 26 (expected 26) |
| T7 A7 zip_plus4 filled only on those rows, policies | PASS | 26 (expected 26) |
| T7 A7 ZIPs that are not 5 digits, claims | PASS | 0 (expected 0) |
| T7 A7 ZIPs that are not 5 digits, policies | PASS | 0 (expected 0) |
| T7 A8 reportedCity dropped, claims | PASS | absent |
| T7 A8 reportedCity dropped, policies | PASS | absent |
| T7 A10 claims using codes 11-19 | PASS | 139,539 (expected 139,539) |
| T7 A10 policies using codes 11-19 | PASS | 149,057 (expected 149,057) |
| T7 B1 claims.originalConstructionDate (construction_date_is_placeholder) | PASS | 142,388 nulled, 142,388 flagged (expected 142,388) |
| T7 B2 claims.originalNBDate (nb_date_is_placeholder) | PASS | 38 nulled, 38 flagged (expected 38) |
| T7 B3 claims.mostRecentPaymentDate (payment_date_is_placeholder) | PASS | 40 nulled, 40 flagged (expected 40) |
| T7 B4 claims.mostRecentPaymentDate (payment_date_is_after_snapshot) | PASS | 2 nulled, 2 flagged (expected 2) |
| T7 B6 claims.baseFloodElevation (base_flood_elevation_is_placeholder) | PASS | 2,503 nulled, 2,503 flagged (expected 2,503) |
| T7 B6 claims.lowestAdjacentGrade (lowest_adjacent_grade_is_placeholder) | PASS | 162 nulled, 162 flagged (expected 162) |
| T7 B6 claims.lowestFloorElevation (lowest_floor_elevation_is_placeholder) | PASS | 1,002 nulled, 1,002 flagged (expected 1,002) |
| T7 B7 claims.interiorWaterDepth (interior_water_depth_is_placeholder) | PASS | 3,153 nulled, 3,153 flagged (expected 3,153) |
| T7 B7 claims.exteriorWaterDepth (exterior_water_depth_is_placeholder) | PASS | 2,588 nulled, 2,588 flagged (expected 2,588) |
| T7 B1 policies.originalConstructionDate (construction_date_is_placeholder) | PASS | 936 nulled, 936 flagged (expected 936) |
| T7 B5 policies.propertyPurchaseDate (purchase_date_is_placeholder) | PASS | 71 nulled, 71 flagged (expected 71) |
| T7 B6 policies.baseFloodElevation (base_flood_elevation_is_placeholder) | PASS | 2,979 nulled, 2,979 flagged (expected 2,979) |
| T7 B6 policies.lowestAdjacentGrade (lowest_adjacent_grade_is_placeholder) | PASS | 177 nulled, 177 flagged (expected 177) |
| T7 B6 policies.lowestFloorElevation (lowest_floor_elevation_is_placeholder) | PASS | 1,731 nulled, 1,731 flagged (expected 1,731) |
| T7 C1 code 98/99 not counted | PASS | 69,176 (expected 69,176) |
| T7 C1 of those, positive payment | PASS | 5,527 (expected 5,527) |
| T7 C4 voided before start | PASS | 1,051 (expected 1,051) |
| T7 D cancelled policies (not_cancelled false) | PASS | 29,990 (expected 29,990) |
| T7 C6 flood zone Unknown, claims | PASS | 36,957 (expected 36,957) |
| T7 C11 GEOID state conflicts | PASS | 195 (expected 195) |
| T7 C11 GEOID county conflicts | PASS | 405 (expected 405) |
| T7 C11 community conflicts | PASS | 1,561 (expected 1,561) |
| T7 C12 building value $1B+ | PASS | 870 (expected 870) |
| T7 C13 undefined cause codes | PASS | 15 (expected 15) |
| T7 C14 both FIRM flags false | PASS | 846,721 (expected 846,721) |
| T7 R8 claims in policy era, AL, 2009-2025 | PASS | 9,200 (expected 9,200) |
| T7 C2 anomaly, claims | PASS | 74 (expected 74) |
| T7 C3 anomaly, policies | PASS | 3 (expected 3) |
| T7 C8A anomaly, claims | PASS | 368 (expected 368) |
| T7 C8B anomaly, claims | PASS | 1,779 (expected 1,779) |
| T7 C8C anomaly, claims | PASS | 5,566 (expected 5,566) |
| T7 C8D anomaly, claims | PASS | 23,740 (expected 23,740) |
| T7 C9A anomaly, policies | PASS | 17,959 (expected 17,959) |
| T7 C9B anomaly, policies | PASS | 530 (expected 530) |
| T7 C9C anomaly, policies | PASS | 12 (expected 12) |
| T7 C10A anomaly, claims | PASS | 8,972 (expected 8,972) |
| T7 D_NO_REASON anomaly, claims | PASS | 5,353 (expected 5,353) |
| T7 D_FOUNDATION_0 anomaly, claims | PASS | 1,300,543 (expected 1,300,543) |
| T7 D_FOUNDATION_0 anomaly, policies | PASS | 335,958 (expected 335,958) |
| T7 C7 extra rows, claims | PASS | 6,305 (expected 6,305) |
| T7 C7 extra rows, policies | PASS | 7,808 (expected 7,808) |
| T7 no unplanned change in 82 other columns, claims | PASS | 0 values differ |
| T7 no unplanned change in 82 other columns, policies | PASS | 0 values differ |
| T7 total values changed in claims.reportedZipCode | PASS | 296 (expected 296) |
| T7 total values changed in policies.reportedZipCode | PASS | 26 (expected 26) |
| T7 total values changed in policies.censusGeoid | PASS | 687,026 (expected 687,026) |
| T7 total values changed in policies.nfipRatedCommunityNumber | PASS | 692,861 (expected 692,861) |
| T7 total values changed in policies.cancellationVoidanceReasonCode | PASS | 5,820 (expected 5,820) |
| T7 every anomaly has an explanation | PASS | 0 without |
| T8 raw_claims identical before and after | PASS | 1,440,082 rows, fingerprint 8779810119046544327 |
| T8 raw_policies identical before and after | PASS | 692,868 rows, fingerprint 7436285213032532465 |

## Anomalies

| | | | |
|---|---|---|---|
| C10A | Water depth is exactly 99 | claims | 8,972 |
| C10B | Extreme water depth | claims | 702 |
| C2 | Negative net payment | claims | 74 |
| C3 | Negative policy cost or premium | policies | 3 |
| C7 | Possible duplicate | claims | 9,316 |
| C7 | Possible duplicate | policies | 11,065 |
| C8A | Payment dated before the loss | claims | 368 |
| C8B | Claim opened before the loss | claims | 1,779 |
| C8C | Building built after the loss | claims | 5,566 |
| C8D | First policy dated after the loss | claims | 23,740 |
| C9A | First policy dated after this policy started | policies | 17,959 |
| C9B | Cancelled before it started | policies | 530 |
| C9C | Ends on or before it starts | policies | 12 |
| D_FOUNDATION_0 | Foundation type not reported | claims | 1,300,543 |
| D_FOUNDATION_0 | Foundation type not reported | policies | 335,958 |
| D_NO_REASON | Paid nothing, no reason given | claims | 5,353 |

## Occupancy group

| | | |
|---|---|---|
| claims | Single-family | 1,193,873 |
| claims | Non-residential | 97,422 |
| claims | 2-4 unit residential | 70,231 |
| claims | 5+ unit residential | 56,448 |
| claims | Residential condo association | 11,174 |
| claims | Residential unit in multi-unit building | 6,036 |
| claims | Residential mobile home | 4,713 |
| claims | Unknown | 185 |
| policies | Single-family | 566,142 |
| policies | Non-residential | 63,794 |
| policies | 5+ unit residential | 31,170 |
| policies | 2-4 unit residential | 22,473 |
| policies | Residential condo association | 3,780 |
| policies | Residential unit in multi-unit building | 3,693 |
| policies | Residential mobile home | 1,815 |
| policies | Unknown | 1 |

## Flood zone group

| | | |
|---|---|---|
| claims | High-risk (A/V) | 988,593 |
| claims | Moderate/low (B/C/X) | 412,801 |
| claims | Unknown | 36,957 |
| claims | Undetermined (D) | 1,731 |
| policies | High-risk (A/V) | 437,608 |
| policies | Moderate/low (B/C/X) | 255,160 |
| policies | Unknown | 58 |
| policies | Undetermined (D) | 42 |

## FIRM status

| | | |
|---|---|---|
| claims | Unknown | 847,843 |
| claims | Post-FIRM | 488,377 |
| claims | Pre-FIRM | 103,862 |
| policies | Post-FIRM | 425,706 |
| policies | Unknown | 202,614 |
| policies | Pre-FIRM | 64,548 |

## Data caveats

| | | |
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
