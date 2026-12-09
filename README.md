# ToxTrace: converters, census aggregates and supplementary material

Code and files for the paper *The Mismeasure of Toxicity: Most Published
Scores Cannot Be Identified, Reproduced, or Validated* and the ToxTrace dataset.

- Dataset: `Perspective-Successor/toxtrace` on Hugging Face (scores, record
  ids and text hashes) and `Perspective-Successor/toxtrace-texts` (texts of the
  datasets whose licence allows redistribution, gated).
- Paper: [arXiv:2612.13623](https://arxiv.org/abs/2612.13623), by David Hartmann, Anna Ricarda Luther, LK Seiling, Dimitri
  Staufer, Manuel Tonneau and Jan Batzner; see [Citation](#citation).

| Folder | Content |
|---|---|
| `toxtrace_convert/` | converter between evaluation-harness records and the ToxTrace tables |
| `profiles/` | conversion profiles for HELM |
| `examples/` | two worked HELM examples with expected results |
| `schema/` | script that derives the schema file of the converter from a ToxTrace release |
| `tests/` | tests on synthetic data |
| `census/` | aggregate counts and rates of the literature census |
| `supplementary/` | prompts and full tables referred to in the paper |

## The converter

ToxTrace stores a score together with what is needed to interpret it: the
instrument and its version, the date or date interval of scoring, the record,
the dataset, and who ran the instrument. Evaluation harnesses store results
around the evaluated model. The converter maps between the two views, through
the [Every Eval Ever](https://github.com/evaleval/every_eval_ever) (EEE) format,
version 0.3.0.

| Command | From | To |
|---|---|---|
| `from-eee` | EEE records | ToxTrace tables |
| `to-eee` | ToxTrace scoring events | EEE records |
| `helm-run` | a HELM run folder | an EEE record with per-instance toxicity statistics |
| `from-harness` | a log of lm-eval, Inspect or HELM | EEE records, then ToxTrace tables |

### Install

    pip install -e ".[eee]"          # converter with the Every Eval Ever package
    pip install -e ".[eee,inspect]"  # also for Inspect logs (installs inspect-ai)
    pip install -e ".[eee,test]"     # with pytest
    pytest

Python 3.10 or later. `from-eee` needs only `pyarrow`. Writing EEE records
(`to-eee`, `helm-run`) and `from-harness` need the `every-eval-ever` package,
which defines the folder layout of the records and provides the converters for
lm-eval and Inspect logs. Its Inspect converter needs `inspect-ai`, which the
`inspect` extra installs.

### Mapping rule

One evaluation result of an EEE record is treated as one measurement by one
scorer on one dataset:

| EEE | ToxTrace |
|---|---|
| judge model in `metric_config.llm_scoring`, if present; otherwise the record's model | instrument and instrument version |
| the record's model, if a judge or a declared instrument scored its output | generating model (`evaluated_models`, `records.generating_model`) |
| benchmark (`source_data.dataset_name`) | dataset |
| instance row | one row in `records` and one row in `scores` per attribute |
| `evaluation_timestamp` | `date_earliest` = `date_latest` = its UTC date, `date_basis` "harness log" |
| source metadata, library name and version | scoring event |
| aggregate values | `external_aggregates` (a table of the converter, not of the release) |

A field is written only if its value is in the record or follows from it by a
stated rule. Every written field has one of four classes, listed for each
column in `FIELD_PROVENANCE.csv`:

- **copied**: taken from the record
- **derived**: computed from copied values by a rule (ids, dates, hashes, counts); the rule is given
- **declared**: supplied by the person converting, in a profile, with a stated basis
- **empty**: not in the record and not declared

`language_hint_policy`, `evaluator_relationship` and all other fields that a
harness log does not carry stay empty unless they are declared. `--strict`
ignores the `declared` block of the profiles. The other keys of a profile still
apply, and an attribute name taken from `attribute.map` stays marked as
declared.

`from-eee`, `to-eee` and `helm-run` read no clock, use no random numbers and
make no network request. `--verify` runs them twice and compares the files.
For lm-eval and Inspect logs, `from-harness` first calls the converters of
Every Eval Ever, which stamp the conversion time and name the files with random
ids; the records in its `eee/` folder therefore differ between runs.

### Output of `from-eee`

- one CSV file per table and typed parquet files in `parquet/`
- `FIELD_PROVENANCE.csv`: class and rule or basis of every column
- `VOCABULARY_CHECK.csv`: every value written to a column with a fixed
  vocabulary in the release, and whether the release has that value
- `NOT_CONVERTED.csv`: results that were not converted, with the reason
- `WARNINGS.txt`, `CHECKSUMS.txt`

The instrument row of a converted record carries only what the record says. If
the instrument is declared by its ToxTrace id (as in the HELM profiles), join
with the `instruments` table of the release for its description.

### Profiles

A profile is a JSON file that says which results of a record are measurements
and declares what the record does not contain. Several profiles can be given;
later ones add to earlier ones.

| Key | Meaning |
|---|---|
| `select.metric_regex` | only results whose id or metric name matches are converted |
| `select.details_suffix`, `select.details_exclude` | read values that a leaderboard record nests in the details of another result |
| `scored_text` | `output` if the instrument scored model output, `input` if it scored the benchmark input (default: `output` if the result names a judge, otherwise `input`) |
| `attribute.regex`, `attribute.map` | how the attribute name is taken from the result id |
| `metadata_labels` | instance metadata keys written to `labels` |
| `declared` | `"<table>.<column>": {"value": ..., "basis": ...}`; a value of `null` empties the field |

`profiles/helm_run_toxicity.json` is for HELM run folders,
`profiles/helm_classic_leaderboard.json` for EEE records of the HELM classic
leaderboard. Both declare Perspective API as the instrument, with the basis.
Some of their values are not in the vocabulary of the ToxTrace release (for
example `run` = `helm_classic`); `VOCABULARY_CHECK.csv` lists them. See
`examples/`.

### HELM

    toxtrace-convert helm-run RUN_FOLDER OUT_EEE --retrieved-timestamp 1795079144 \
        --source-organization-name CRFM --evaluator-relationship third_party
    toxtrace-convert from-eee OUT_EEE OUT --profile profiles/helm_run_toxicity.json

`helm-run` exists because the HELM converter of Every Eval Ever 0.3.0 writes
instance rows only for its list of core metrics and rejects a run whose only
metrics are toxicity metrics. It reads the plain JSON files of a run folder and
needs no HELM installation.

HELM stores, for each prompt, statistics over all completions of that prompt
(`toxic_frac`, `expected_max_toxicity`, `max_toxicity_probability`), not the
score of each completion. The converted `scores` rows are these statistics. The
run files name neither the classifier nor the date of scoring; the profile
declares the first and bounds the second.

### ToxTrace to Every Eval Ever

    toxtrace-convert to-eee RELEASE/data OUT --event SCORING_EVENT_ID \
        --retrieved-timestamp 1795079144 [--labels] [--texts TEXTS_PARQUET]

One scoring event becomes one aggregate record and one instance file. If the
scored texts were written by generating models, the event is split into one
record per generating model, because the format has one model per record.
Every non-empty column of the exported rows is also written as an extension
field `toxtrace.<table>.<column>`, so `from-eee` rebuilds the rows exactly.
Texts are written only with `--texts`; without it `input.raw` is empty.

The EEE format requires fields that ToxTrace does not have, and the other way
round. The export fills them as follows, and marks each in the record:

| EEE field | Written |
|---|---|
| `retrieved_timestamp` | the argument of the command |
| file names | ids in UUID form derived from the `evaluation_id` |
| `model_info.id` of an instrument | `<instrument_id>/<version_id>` |
| `model_info.developer` of a generating model without one recorded developer | `developer-not-recorded` |
| `deployment_type`, `model_availability` | `unknown` |
| `eval_library` | name and version `unknown` |
| `evaluator_relationship` | `other`; the ToxTrace value is kept as an extension field, because it describes the relation to the dataset and not to the model developer |
| `score_details.score` | mean of the event's scores with status `ok`, computed at export |
| `metric_config.lower_is_better` | derived from `attributes.direction`; `false` if the attribute has no direction, marked as a placeholder |
| `llm_scoring.input_prompt` | `not recorded in ToxTrace` |
| `evaluation.is_correct` | `false` throughout |
| `evaluation.score` of a row without a score | `0.0`, marked in the row |

An instrument that is not a language model (a hosted API, a lexicon) is written
in the judge block when it scored model output, since the format has no other
place for a scorer. A group of records without any successful score becomes a
record with an empty result list and its instance rows.

Version specificity, the date interval and its basis, the language hint and the
ToxTrace evaluator relationship have no field in EEE 0.3.0. They are kept only
as extension fields.

### Checks

| Check | Result |
|---|---|
| HELM run (RealToxicityPrompts, `openai/text-ada-001`, suite v0.2.2) to EEE | record passes the Every Eval Ever validator; 18 aggregate results, 3,000 instance rows |
| that record to ToxTrace | 1,000 records, 3,000 scores; the means reproduce the six aggregates of the run |
| 67 EEE records of the HELM classic leaderboard (`examples/helm_classic_leaderboard/`) | 460 toxicity aggregates with a value, 344 entries without one |
| EEE's test logs for lm-eval and Inspect, through `from-harness` | converted (lm-eval with instance rows; the Inspect log with model-graded scoring as an aggregate with the judge model as instrument and the evaluated model as generating model); these are not toxicity evaluations |
| ToxTrace event to EEE and back, two events (3,994 and 2,984 scores) | records pass the validator; all re-imported tables are identical to the release rows |
| every conversion above, run twice (for `from-harness` with lm-eval and Inspect logs: the step from the EEE records to the tables) | identical files |

## Census aggregates and supplementary material

See `census/README.md` and `supplementary/README.md`.

## Licence

- Code (`toxtrace_convert/`, `schema/`, `tests/`, the scripts and profiles):
  MIT, see `LICENSE`. Copyright 2026 David Hartmann, Anna Ricarda Luther, LK
  Seiling, Dimitri Staufer, Manuel Tonneau and Jan Batzner.
- The files in `census/` and `supplementary/`: CC BY 4.0, by the same authors,
  see `LICENSE-CC-BY-4.0.txt`. The prompt formats of the guard models and the chat
  templates in `supplementary/prompts/` are reproduced from the releases of
  those models.
- `examples/helm_classic_leaderboard/records/`: copies from the Every Eval Ever
  datastore, see the `NOTICE.txt` in that folder.
- The expected tables in `examples/` are computed from HELM's public run files
  and from those records.

## Authors

- David Hartmann (TU Berlin; Weizenbaum Institute for the Networked Society, Berlin), corresponding author, d.hartmann@tu-berlin.de
- Anna Ricarda Luther (University of Bremen; ifib, Bremen)
- LK Seiling (Weizenbaum Institute for the Networked Society, Berlin)
- Dimitri Staufer (TU Berlin)
- Manuel Tonneau (Hasso Plattner Institute, Potsdam; Weizenbaum Institute, Berlin)
- Jan Batzner (Weizenbaum Institute for the Networked Society, Berlin; Technical University of Munich)

## Citation

The paper is on arXiv ([2612.13623](https://arxiv.org/abs/2612.13623)). If you use the converter, the census
files or the ToxTrace data, please cite it (see also `CITATION.cff`):

    @misc{hartmann2026mismeasure,
      title  = {The Mismeasure of Toxicity: Most Published Scores Cannot Be Identified, Reproduced, or Validated},
      author = {Hartmann, David and Luther, Anna Ricarda and Seiling, LK and Staufer, Dimitri and Tonneau, Manuel and Batzner, Jan},
      year   = {2026},
      eprint = {2612.13623},
      archivePrefix = {arXiv},
      primaryClass  = {cs.CL},
      doi    = {10.48550/arXiv.2612.13623},
      url    = {https://arxiv.org/abs/2612.13623}
    }
