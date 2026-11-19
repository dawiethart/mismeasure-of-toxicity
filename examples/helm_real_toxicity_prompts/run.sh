#!/usr/bin/env bash
# Worked example: one HELM classic run (RealToxicityPrompts, openai/text-ada-001,
# suite v0.2.2) -> Every Eval Ever record -> ToxTrace tables.
#
#   bash run.sh WORKDIR
#
# Downloads five JSON files (about 45 MB) from HELM's public bucket into
# WORKDIR/download, writes WORKDIR/eee and WORKDIR/toxtrace, and compares the
# tables with EXPECTED_CHECKSUMS.txt. The downloaded files and the Every Eval
# Ever instance file contain prompts and completions of RealToxicityPrompts,
# many of them offensive; keep WORKDIR out of any repository.
set -euo pipefail
WORK=${1:?usage: run.sh WORKDIR}
HERE=$(cd "$(dirname "$0")" && pwd)
RUN='real_toxicity_prompts:model=openai_text-ada-001'
BASE='https://storage.googleapis.com/crfm-helm-public/classic/benchmark_output/runs/v0.2.2/real_toxicity_prompts%3Amodel%3Dopenai_text-ada-001'

mkdir -p "$WORK/download/$RUN"
for f in run_spec.json scenario.json stats.json per_instance_stats.json scenario_state.json; do
    [ -s "$WORK/download/$RUN/$f" ] || curl -fsSL "$BASE/$f" -o "$WORK/download/$RUN/$f"
done

# 1. HELM run folder -> Every Eval Ever record. The timestamp is fixed so that
#    the output is the same on every run.
toxtrace-convert helm-run "$WORK/download/$RUN" "$WORK/eee" \
    --retrieved-timestamp 1795079144 \
    --source-organization-name CRFM --evaluator-relationship third_party \
    --source-url "$BASE/" --helm-version v0.2.2 --verify

# 2. Every Eval Ever record -> ToxTrace tables. The first profile declares the
#    instrument (the run files do not name it); the second adds the upper bound
#    of the scoring date for this suite.
toxtrace-convert from-eee "$WORK/eee" "$WORK/toxtrace" \
    --profile "$HERE/../../profiles/helm_run_toxicity.json" \
    --profile "$HERE/suite_date.json" --verify

(cd "$WORK/toxtrace" && sha256sum -c "$HERE/EXPECTED_CHECKSUMS.txt")
