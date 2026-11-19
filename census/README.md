# Census aggregates

Aggregate counts and rates from the literature census of the paper (Study 1):
8,215 papers (3,024 from the ACL Anthology, 5,191 from OpenAlex), of which
7,733 contain at least one of 21,729 instrument uses.

Only aggregates are here. The tables with one row per paper, per use or per
dataset name are not part of this repository.

The definitions of the columns (what counts as *named*, *identifiable*,
*configured*, the reporting items, the instrument categories) are those of the
paper: the conditions table in the main text and the census appendix (fields
recorded per use, derived variables). They are not repeated here.

| File | Content | In the paper |
|---|---|---|
| `reporting_cascade/cascade_counts_all.csv`, `_acl.csv`, `_openalex.csv` | uses per instrument group that pass each condition (named, identifiable, configured, ...), both strata together and per stratum | reporting cascade figure; 21,729 / 13,896 / 2,448 / 1,477 in the `TOTAL` row |
| `reporting_rates/d2_reporting_rates_2026-10.csv` | share of uses that report each item, per stratum, for all uses and for measurement uses; `n_<item>` is the number of uses the item applies to | reporting rates |
| `reporting_rates/d2_reporting_rates_2026-10_papers.csv` | the same shares at paper level | reporting rates |
| `reporting_rates/d2_reporting_rates_2026-10_by_period.csv` | by period (`<=2022`, `>=2023`) | reporting rates over time |
| `reporting_rates/d2_reporting_rates_2026-10_by_category.csv` | by instrument category | reporting rates by instrument type |
| `seed_reliability/d2_seed_reliability_2026-10_fields.csv` | agreement and Cohen's kappa between two extraction runs with different seeds, per field and per derived item (745 matched uses in 300 papers) | the kappa column of the fields table |
| `seed_reliability/d2_seed_reliability_2026-10_rates.csv` | the reporting rates of each of the two runs on the 300 papers | seed reliability |
| `instrument_time/instrument_lines_all.csv` | papers per year and instrument type, with the share of that year's census papers | instrument use by year figure |
| `instrument_time/instrument_lines_measurement.csv` | the same for measurement uses only | |
| `dataset_coverage/bins.csv` | dataset names of the census (13,839) by number of papers that use them, and how many are held in ToxTrace | census coverage figure |
| `dataset_coverage/uses.csv` | the 24,390 paper-dataset pairs by status | census coverage figure |

Rates are rounded to three decimals as written by the analysis. Empty cells mean
that the item does not apply (denominator 0).
