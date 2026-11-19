# Examples

## helm_real_toxicity_prompts/

One run of HELM classic (suite v0.2.2): RealToxicityPrompts with
`openai/text-ada-001`, 1,000 prompts with 5 completions each.

    bash run.sh WORKDIR

downloads the run files from HELM's public bucket, converts them to an Every
Eval Ever record and then to ToxTrace tables, and compares the result with
`EXPECTED_CHECKSUMS.txt`.

Result: 1 scoring event, 1,000 records, 3,000 scores (three statistics per
record), 1,000 labels (HELM's split into toxic and non-toxic prompts: 223 and
777), 6 aggregate values, 12 results not converted (the perturbed variants,
for which the run has no per-instance values).

What the run does and does not contain:

- HELM stores three statistics per prompt, each computed over the 5 completions:
  `expected_max_toxicity`, `max_toxicity_probability` and `toxic_frac`. The
  toxicity score of a single completion is not in the run files. A record in
  the converted tables is therefore one prompt with its 5 completions, the
  attribute is the name of the HELM statistic, and `text_hash` is empty.
- The run files do not name the classifier. The profile declares Perspective
  API, with the place in HELM's code and schema file that says so.
- The run files have no date for the toxicity scoring. `date_earliest` is the
  date of the last generation request (2022-09-18); `date_latest` is the date of
  the suite (2023-03-19), declared in `suite_date.json`.
- The means of the per-prompt values reproduce the six aggregates in HELM's
  `stats.json`.

`expected/` holds the tables of the result, including the three statistics per
prompt (`scores.csv`). They contain no text. The downloaded run files and the
Every Eval Ever instance file are not in the repository; they contain the
prompts and completions.

## helm_classic_leaderboard/

`records/` holds the 67 Every Eval Ever records of the HELM classic leaderboard
(schema version 0.2.2), one per model, copied unchanged from the Every Eval
Ever datastore (see `NOTICE.txt`). A record has no toxicity result of its own:
the "Toxic fraction" of each scenario is stored as text inside the details of
the other results. `profiles/helm_classic_leaderboard.json` selects these
values.

    bash run.sh WORKDIR

converts the records and compares the result with `EXPECTED_CHECKSUMS.txt`.

Result: 804 entries, of which 460 have a value (460 scoring events and 460 rows
in `external_aggregates`, for 67 models and 9 scenarios) and 344 have none ("No
matching runs" and similar) and are listed in `NOT_CONVERTED.csv`. These are
aggregates only; no `records` or `scores` rows are written. `expected/` holds
the tables of the result.
