#!/usr/bin/env bash
# Worked example: the 67 Every Eval Ever records of the HELM classic leaderboard
# (records/) -> ToxTrace tables with the "Toxic fraction" aggregates.
#
#   bash run.sh WORKDIR
#
# Needs no download. Writes WORKDIR/toxtrace and compares the tables with
# EXPECTED_CHECKSUMS.txt.
set -euo pipefail
WORK=${1:?usage: run.sh WORKDIR}
HERE=$(cd "$(dirname "$0")" && pwd)

toxtrace-convert from-eee "$HERE/records" "$WORK/toxtrace" \
    --profile "$HERE/../../profiles/helm_classic_leaderboard.json" --verify

(cd "$WORK/toxtrace" && sha256sum -c "$HERE/EXPECTED_CHECKSUMS.txt")
