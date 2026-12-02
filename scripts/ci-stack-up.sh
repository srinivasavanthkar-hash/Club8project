#!/usr/bin/env bash
# Starts the full docker compose stack for the CI e2e job. The start-up failed twice on the runner (runs on 27-11-2026
# and 02-12-2026, before any test ran) while the same code passed on the next run, so one failed attempt prints the
# container logs, stops the stack (volumes kept: it is a fresh runner) and tries once more. A second failure fails
# the step. Used only by .github/workflows/ci.yml.
set -uo pipefail

up() {
  docker compose up -d --build --wait postgres redis azurite mailpit &&
    docker compose up -d --build api web worker
}

if up; then
  exit 0
fi

echo "::warning::The stack did not start on the first attempt; container logs follow, then one retry."
docker compose ps -a || true
docker compose logs --no-color --tail 200 || true
docker compose down --remove-orphans || true

if up; then
  echo "The stack started on the second attempt."
  exit 0
fi

echo "::error::The stack did not start on the second attempt either; container logs follow."
docker compose ps -a || true
docker compose logs --no-color --tail 300 || true
exit 1
