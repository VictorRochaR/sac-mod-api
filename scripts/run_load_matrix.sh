#!/usr/bin/env bash
# Reproduces the measurements in docs/teste-de-carga.md.
# Usage: scripts/run_load_matrix.sh <outdir>
# Needs: docker compose, free host port ${API_PORT:-8010}. The LLM is a mock with 400 ms mean latency.
set -euo pipefail
OUT=${1:?usage: run_load_matrix.sh <outdir>}
mkdir -p "$OUT"
export API_PORT=${API_PORT:-8010} RATE_LIMIT_PER_MINUTE=0
SECONDS_PER_LEVEL=${SECONDS_PER_LEVEL:-20}

up() { # workers, cache
  WORKERS=$1 SEMANTIC_CACHE_ENABLED=$2 docker compose --profile loadtest up -d --force-recreate api mock-llm >/dev/null
  for _ in $(seq 1 90); do curl -sf "localhost:$API_PORT/health" >/dev/null && return 0; sleep 2; done
  echo "API did not come up" >&2; return 1
}

gen() { # label levels [extra args]
  docker compose --profile loadtest run --rm --no-deps -v "$PWD/scripts:/scripts:ro" api \
    python -I /scripts/load_test.py --base-url http://api:8000 --llm-url http://mock-llm:9000/v1 \
    --seconds "$SECONDS_PER_LEVEL" --label "$1" --levels "$2"
}

for workers in 1 4; do
  up "$workers" false
  gen "Cache off, $workers worker(s)" 1,10,25,50,100,150 > "$OUT/cache_off_${workers}w.md"
done

up 4 true
gen "Cache on, 4 workers" 1,10,25,50,100,150 > "$OUT/cache_on_4w.md"

# Capacity ceiling: several generator processes at once, so the generator is not the bottleneck.
for workers in 1 4; do
  up "$workers" false
  for i in 1 2 3 4; do gen "generator $i" 100 > "$OUT/ceiling_${workers}w_$i.md" & done
  wait
done
echo "done: $OUT"
