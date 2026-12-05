# P League Mahjong Analytics Tracker

Complete checklist for device setup, Chrome Tampermonkey capture,
PowerShell ingestion into PostgreSQL (p_league_mahjong), pgAdmin 4 checks,
and GitHub updates.

---

## Phase 1: New Device Setup (Chrome, Tampermonkey, Python & PostgreSQL)
- [ ] Clone the repository and open PowerShell in the project folder:
    git clone https://github.com/AirVizzle/P-League.git "D:\P League\p-league-tracker"
    cd "D:\P League\p-league-tracker"
- [ ] Install Chrome and Tampermonkey (if setting up a new device):
  - [ ] Install Tampermonkey from the Chrome Web Store or restore your backup
        via Tampermonkey Dashboard -> Utilities -> Import.
  - [ ] Confirm your Mahjong Soul replay userscript is Enabled and saves
        .bin files to p-league-tracker\raw_replays\.
- [ ] Install Python dependencies:
    py -m pip install "psycopg[binary]" ms-api
- [ ] Ensure PostgreSQL runs on localhost:5432 with database p_league_mahjong,
      user postgres, and your local password set in parser\load_to_postgres.py.
- [ ] Initialize tables and indexes on a fresh database only:
  - [ ] Open sql\analytics_queries.sql in pgAdmin 4 Query Tool connected to
        p_league_mahjong, copy the commented CREATE TABLE and CREATE INDEX block
        (including loser_account_id on fact_hands and VARCHAR(32) tile_code
        on fact_tile_events), and run it once.
- **Verification:** Confirm the Tampermonkey script is active in Chrome, run
  py -c "import psycopg; from ms import protocol_pb2; print('Ready')"
  in PowerShell, and verify all 5 tables appear in pgAdmin 4.

---

## Phase 2: Open Chrome & Capture Game Logs with Tampermonkey
- [ ] Open Google Chrome with Tampermonkey enabled before loading Mahjong Soul.
- [ ] Log in to Mahjong Soul and open Logs (or Tournament / Friendly matches).
- [ ] Open each P League match replay and let it finish loading.
- [ ] Trigger the .bin export from your userscript so it saves straight into
      p-league-tracker\raw_replays\.
- [ ] Repeat for every match in the session.
- **Verification:** Run
  Get-ChildItem raw_replays\*.bin | Sort-Object LastWriteTime -Descending | Select-Object -First 5
  in PowerShell and confirm each new replay_..._<uuid>.bin file is non-empty.

---

## Phase 3: Navigate in PowerShell & Run the Loader Script
- [ ] Open PowerShell and cd directly into p-league-tracker:
    cd "D:\P League\p-league-tracker"
- [ ] Run the PostgreSQL loader:
    py parser\load_to_postgres.py
- [ ] Existing .bin files use ON CONFLICT upserts, so re-running does not
      create duplicate matches, hands, or events.
- **Verification:** Confirm PowerShell prints
  [LOADED] replay_..._<uuid>.bin -> match_uuid=<uuid> (<N> hands, <M> actions)
  with non-zero counts and no Python tracebacks.

---

## Phase 4: Verify Loaded Data in pgAdmin 4
- [ ] Open sql\analytics_queries.sql in pgAdmin 4 Query Tool.
- [ ] Highlight only one SELECT query at a time (skip the commented CREATE
      TABLE block) and press F5:
  - [ ] Section 1.1: Total row counts across all 5 tables.
  - [ ] Section 1.2: Event counts (DRAW, DISCARD, RIICHI, CHI, PON, KANs).
  - [ ] Section 2.2: Player standings, games played, total Uma, avg placement.
  - [ ] Section 3.1 & 3.3: Winning hands, deal-in losers, win/deal-in rates.
  - [ ] Section 4.3 & 4.4: Riichi declarations, calls, Riichi/call rates.
- **Verification:** Confirm Data Output shows your match UUID, player names,
  deal-in losers, and updated counts with zero SQL errors.

---

## Phase 5: Push Scripts, Queries & README to GitHub
- [ ] Stage, commit, and push updates (do not commit passwords):
    cd "D:\P League\p-league-tracker"
    git status
    git add README.md parser/load_to_postgres.py sql/analytics_queries.sql
    git commit -m "Update README checklist and P League tracker scripts"
    git push origin main
- **Verification:** Confirm git push origin main succeeds and git status
  reports your branch is up to date with origin/main.

---

## Troubleshooting Quick Checks
- 0 hands or actions on newer replays: Unwrap res.data via pb.Wrapper() and
  read details.actions (action_item.result) for version 210715+.
- StringDataRightTruncation on tile_code: Run
  ALTER TABLE fact_tile_events ALTER COLUMN tile_code TYPE VARCHAR(32);
- relation "dim_players" already exists in pgAdmin 4: Highlight only the
  specific SELECT query before pressing F5.
