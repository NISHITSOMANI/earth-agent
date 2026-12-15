# 11. District currency: four kinds of refusal, and the one a diff cannot find

- **Status:** Accepted
- **Date:** 2026-12-15
- **Phase:** P1-13
- **Amends:** [ADR 0006](0006-boundary-source-and-district-key.md) — Ladakh has **eight** districts, not seven
- **Evidence:** the Local Government Directory's own current district list, read 2026-12-15, plus the state gazette notification behind each change

## Context

ADR 0006 settled the principle: *districts changed since the boundary file's ~2023
vintage must be refused, not approximated*, because we cannot compute a statistic for
a polygon we do not have. It could not settle the list. The upstream BharatMaps
service is token-gated, LGD's own district reports are behind a captcha, and Phase 0
enumerated only the two changes it happened to trip over — Ladakh and Rajasthan.

P1-04 therefore shipped a change table that refused **Rajasthan and Ladakh whole**,
on the reasoning that a district abolished in 2024 returns its territory to
neighbours we could not yet name, so the neighbours were suspect too.

That reasoning was right. Applying it to only the two states somebody had already
mentioned was not. The cost showed up in both directions:

- **29 Rajasthan districts were refused that never changed.** Barmer and Udaipur were
  unanswerable for no reason at all.
- **All eleven Delhi districts were answered for**, and every one of them was wrong.
  Delhi was reorganised from 11 districts to 13 on 2025-12-25, with Shahdara dissolved
  and nine "erstwhile districts" remapped. Not one Delhi polygon in the file is
  current, and the product was serving all eleven without a word.

The second is the serious one. A refusal we did not need is a visible cost. A
confident number for a district that no longer exists as drawn is the failure this
whole project is organised against.

## Decision

### 1. Enumerate against LGD, not against intuition

The Local Government Directory published **790 districts on 2026-12-15**. Its
captcha-free dropdown service — `POST /dwr/call/plaincall/lgdDwrDistrictService.getDistrictList.dwr`
with `c0-param0=number:<state_code>` **and `instanceId=0`** — returns code, name and
effective date for every district, and reproduces that 790 exactly.

`tools/check_district_currency.py` is that reconciliation, run on demand. It
currently reports **zero unexplained differences** in both directions.

Two traps, both of which cost somebody an afternoon:

- **Without `instanceId=0` the service returns an exception and no data.** In a drift
  check, no data looks exactly like no drift. The tool therefore refuses to report a
  clean result when it receives nothing, rather than passing by default. This is the
  same failure-open bug Phase 0 found in its battery guard, and the same fix.
- **LGD's `effectiveDate` is a legal effective date only for recently created
  districts.** For long-standing ones it is a record-modification timestamp: Kargil
  carries 2026-10-29, which is after the Sankoo notification, not a boundary change.
  It must never be shown to a user as a change date.

### 2. Four kinds of refusal, because the apology differs

| Status | Count | What it means |
|---|---|---|
| `abolished` | 10 | The district no longer exists. Our polygon describes nothing. |
| `boundary_cut` | 36 | It still exists, same name and same LGD code, but territory was carved out. Our polygon over-covers. |
| `key_defect` | 3 | The row is unsound regardless of any change. |
| `missing` | 20 | It exists today and we have no polygon for it at all. |

**`boundary_cut` is the largest group and the whole reason this task was not a
scripting exercise.** Nothing about the key changed — same name, same LGD code, same
everything a diff can see — and the shape underneath is different. The currency
checker cannot find these. Only reading the notifications can. They include all ten
surviving Delhi districts, the twelve Rajasthan districts that absorbed the abolished
nine, Leh and Kargil, and eleven parents elsewhere that each lost one district:
Rewa, Satna, Chhindwara, Lower Subansiri, West Kameng, East Kameng, Phek,
Banas Kantha, Hisar, South Goa, Prakasam and Alluri Sitharama Raju.

### 3. A rename is not a change

Five districts were renamed with no boundary change: Karimganj → Sribhumi,
Aurangabad → Chhatrapati Sambhajinagar, Osmanabad → Dharashiv,
Ahmednagar → Ahilyanagar, Ramanagara → Bengaluru South. **These stay answerable.**
Refusing a district because somebody renamed it would be refusing a question we can
answer perfectly well. The current name is reported on the answer and resolves in
lookup — derived automatically from the change table, so there is no second place to
forget to update.

Odisha separately substituted the English spellings of twelve district names by
Gazette Extraordinary No. 2676 of 2026-06-22. The gazette is explicit that this
"shall not be construed as effecting any change in their names", so it is neither a
rename nor a boundary change — but it **is** a dated legal substitution of the exact
strings this file stores, so it is recorded with its date rather than buried in an
undated spelling table. The first research pass dismissed these as orthographic
drift; the adversarial check found the gazette.

### 4. Counts that reconcile, as a standing test

785 file rows − 2 non-LGD rows (Muzaffarabad and Mirpur, both `dist_lgd = 0`)
− 13 rows LGD does not carry + 20 districts we lack = **790**, which is what LGD
published. A test asserts this. If it stops holding, something has been
mis-enumerated, and that is better found by CI than by a user.

**736 of 785 districts are answerable** — up from 733 under the cruder rule, but a
materially different and more honest set.

## Corrections to earlier records

| Earlier | Correct |
|---|---|
| ADR 0006: "Ladakh shows 2 districts instead of 7" | **8.** Sankoo (LGD 802) was notified 2026-10-16, after Phase 0 was written. |
| ADR 0006 / P1-04: Ladakh's five new districts dated 2026-04-29 | **Notified 2026-04-27.** 2026-04-29 is the inauguration. |
| P1-04: Rajasthan abolitions dated 2024-12-28 | **2024-12-29.** 2024-12-28 is the cabinet decision; the gazette is the operative date. |
| ADR 0006: "the file holds 783 real districts" | 783 is right, but two of the excluded rows are Mahe and Yanam — Census districts LGD never carried — not changes. |
| P1-04: "the attribute table is keyed to Census 2011" | Too kind. `year_stat` is a **mixed-vintage composite**: 622 rows read `2011_c`, the rest scatter across 2012–2023. No single date describes the file. |

## Consequences

- **Delhi, which was being answered, is now refused whole.** That is the point.
- The refusal rules now rest on an enumeration that reconciles exactly with the
  primary source, and a tool that re-checks it.
- **What this still cannot see:** inter-state boundary alterations. The
  Assam–Arunachal Pradesh agreement of 2023-04-20 covers 123 disputed villages and is
  still being implemented. Districts along that border may be stale in a way neither
  the gazette enumeration nor the LGD check catches. Recorded in
  `district_changes.yaml` under `open_questions` rather than left implicit.
- **Whether Itanagar Capital Complex is legally a district is unresolved** — the state
  portal advertises 28, LGD counts 27. The row is refused either way, because its
  `dist_lgd` of 766 is the code LGD assigns to Mauganj in Madhya Pradesh.
- Running the currency check is now a recurring obligation, not a one-off. India
  created ten districts in the twelve months to December 2026.
