set shell := ["bash", "-cu"]
set windows-shell := ["C:/Program Files/Git/bin/bash.exe", "-cu"]

csv_dir := "data/postcodes"
postcode_column := "Postcode"
logs_dir := "logs"
default_workers := "auto"
default_delay := "0.2"
default_max_pages := "0"
default_batch := "200"

default:
  @just --list

db-up:
  @docker compose up -d

db-down:
  @docker compose down

db-logs:
  @docker compose logs postgres

db-logs-file file=(logs_dir + "/postgres.log"):
  @set -euo pipefail; file="{{file}}"; mkdir -p "$(dirname "$file")"; printf '[%s] [INFO] docker compose logs postgres\n' "$(date '+%Y-%m-%d %H:%M:%S')" | tee "$file"; if docker compose logs postgres 2>&1 | tee -a "$file"; then true; else code=$?; printf '[%s] [ERROR] docker compose logs postgres failed (exit=%s)\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$code" | tee -a "$file"; exit "$code"; fi; echo "Postgres logs written to $file"

db-wait:
  @set -euo pipefail; ready=0; for ((i=0; i<60; i++)); do if docker compose exec -T postgres pg_isready -U postgres -d property_scraper >/dev/null 2>&1; then ready=1; break; fi; sleep 1; done; if [ "$ready" -ne 1 ]; then docker compose logs postgres; echo "Postgres did not become ready in time." >&2; exit 1; fi

migrate:
  @uv run alembic upgrade head

db-reset:
  @docker compose down -v --remove-orphans
  @docker compose up -d
  @just db-wait
  @just migrate

db-reset-log file=(logs_dir + "/db-reset.log"):
  @set -euo pipefail; file="{{file}}"; mkdir -p "$(dirname "$file")"; : >"$file"; log(){ printf '[%s] [%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" "$2" | tee -a "$file"; }; run_step(){ local step="$1"; shift; log INFO "START $step"; if "$@" 2>&1 | tee -a "$file"; then log INFO "DONE  $step"; else local code=$?; log ERROR "FAIL  $step (exit=$code)"; exit "$code"; fi; }; log INFO "db-reset-log start"; run_step "docker compose down -v --remove-orphans" docker compose down -v --remove-orphans; run_step "docker compose up -d" docker compose up -d; log INFO "START wait for postgres readiness"; ready=0; for ((i=0; i<60; i++)); do if docker compose exec -T postgres pg_isready -U postgres -d property_scraper 2>&1 | tee -a "$file"; then ready=1; break; fi; sleep 1; done; if [ "$ready" -ne 1 ]; then docker compose logs postgres 2>&1 | tee -a "$file" || true; log ERROR "FAIL  wait for postgres readiness"; exit 1; fi; log INFO "DONE  wait for postgres readiness"; run_step "uv run alembic upgrade head" uv run alembic upgrade head; log INFO "db-reset-log complete"; echo "db-reset complete. Full log: $file"

seed-db:
  @uv run property-scraper seed-postcodes --csv-dir {{csv_dir}} --postcode-column {{postcode_column}}

seed-db-log file=(logs_dir + "/seed-db.log"):
  @set -euo pipefail; file="{{file}}"; mkdir -p "$(dirname "$file")"; : >"$file"; log(){ printf '[%s] [%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" "$2" | tee -a "$file"; }; run_step(){ local step="$1"; shift; log INFO "START $step"; if "$@" 2>&1 | tee -a "$file"; then log INFO "DONE  $step"; else local code=$?; log ERROR "FAIL  $step (exit=$code)"; exit "$code"; fi; }; log INFO "seed-db-log start"; run_step "uv run property-scraper seed-postcodes --csv-dir {{csv_dir}} --postcode-column {{postcode_column}}" uv run property-scraper seed-postcodes --csv-dir {{csv_dir}} --postcode-column {{postcode_column}}; log INFO "seed-db-log complete"; echo "Seed complete. Full log: $file"

fetch-postcode postcode workers=default_workers delay=default_delay max_pages=default_max_pages batch=default_batch:
  @set -euo pipefail; worker_args=(); if [ "{{workers}}" != "auto" ]; then worker_args=(--workers "{{workers}}"); fi; uv run property-scraper scrape --postcode "{{postcode}}" "${worker_args[@]}" --delay-seconds {{delay}} --max-pages-per-postcode {{max_pages}} --batch-size {{batch}}

fetch-postcode-log postcode file=(logs_dir + "/fetch-postcode.log") workers=default_workers delay=default_delay max_pages=default_max_pages batch=default_batch:
  @set -euo pipefail; file="{{file}}"; mkdir -p "$(dirname "$file")"; : >"$file"; worker_args=(); if [ "{{workers}}" != "auto" ]; then worker_args=(--workers "{{workers}}"); fi; log(){ printf '[%s] [%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" "$2" | tee -a "$file"; }; run_step(){ local step="$1"; shift; log INFO "START $step"; if "$@" 2>&1 | tee -a "$file"; then log INFO "DONE  $step"; else local code=$?; log ERROR "FAIL  $step (exit=$code)"; exit "$code"; fi; }; log INFO "fetch-postcode-log start"; run_step "uv run property-scraper scrape --postcode {{postcode}} workers={{workers}}" uv run property-scraper scrape --postcode "{{postcode}}" "${worker_args[@]}" --delay-seconds {{delay}} --max-pages-per-postcode {{max_pages}} --batch-size {{batch}}; log INFO "fetch-postcode-log complete"; echo "Postcode fetch complete. Full log: $file"

fetch-region region workers=default_workers delay=default_delay max_pages=default_max_pages batch=default_batch:
  @set -euo pipefail; worker_args=(); if [ "{{workers}}" != "auto" ]; then worker_args=(--workers "{{workers}}"); fi; uv run property-scraper scrape --postcode-group "{{region}}" "${worker_args[@]}" --delay-seconds {{delay}} --max-pages-per-postcode {{max_pages}} --batch-size {{batch}}

fetch-region-log region file=(logs_dir + "/fetch-region.log") workers=default_workers delay=default_delay max_pages=default_max_pages batch=default_batch:
  @set -euo pipefail; file="{{file}}"; mkdir -p "$(dirname "$file")"; : >"$file"; worker_args=(); if [ "{{workers}}" != "auto" ]; then worker_args=(--workers "{{workers}}"); fi; log(){ printf '[%s] [%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" "$2" | tee -a "$file"; }; run_step(){ local step="$1"; shift; log INFO "START $step"; if "$@" 2>&1 | tee -a "$file"; then log INFO "DONE  $step"; else local code=$?; log ERROR "FAIL  $step (exit=$code)"; exit "$code"; fi; }; log INFO "fetch-region-log start"; run_step "uv run property-scraper scrape --postcode-group {{region}} workers={{workers}}" uv run property-scraper scrape --postcode-group "{{region}}" "${worker_args[@]}" --delay-seconds {{delay}} --max-pages-per-postcode {{max_pages}} --batch-size {{batch}}; log INFO "fetch-region-log complete"; echo "Region fetch complete. Full log: $file"

fetch-england workers=default_workers delay=default_delay max_pages=default_max_pages batch=default_batch:
  @set -euo pipefail; worker_args=(); if [ "{{workers}}" != "auto" ]; then worker_args=(--workers "{{workers}}"); fi; uv run property-scraper scrape --all-groups "${worker_args[@]}" --delay-seconds {{delay}} --max-pages-per-postcode {{max_pages}} --batch-size {{batch}}

fetch-england-log file=(logs_dir + "/fetch-england.log") workers=default_workers delay=default_delay max_pages=default_max_pages batch=default_batch:
  @set -euo pipefail; file="{{file}}"; mkdir -p "$(dirname "$file")"; : >"$file"; worker_args=(); if [ "{{workers}}" != "auto" ]; then worker_args=(--workers "{{workers}}"); fi; log(){ printf '[%s] [%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" "$2" | tee -a "$file"; }; run_step(){ local step="$1"; shift; log INFO "START $step"; if "$@" 2>&1 | tee -a "$file"; then log INFO "DONE  $step"; else local code=$?; log ERROR "FAIL  $step (exit=$code)"; exit "$code"; fi; }; log INFO "fetch-england-log start"; run_step "uv run property-scraper scrape --all-groups workers={{workers}}" uv run property-scraper scrape --all-groups "${worker_args[@]}" --delay-seconds {{delay}} --max-pages-per-postcode {{max_pages}} --batch-size {{batch}}; log INFO "fetch-england-log complete"; echo "England fetch complete. Full log: $file"
