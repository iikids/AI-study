# Old-OJ 100% Read-Only Migration & 68-Node Auto-Tagging Pipeline (`scripts/migrate_oj/`)

Zero-impact, idempotent migration tool transferring curated local-testdata problems, objective初赛 papers, official solutions/std.cpp, mock contests, and Phase 0/1 self-authored courseware packs from `qycode` and `truing-code` into **智竞学堂 V2** (`POST /api/v1/admin/migrate/bulk-import` + `/data/testdata` + `/data/uploads`).

## Security & Safety Guarantees

1. **100% Read-Only on Source Servers**: Only executes read-only `mongosh` queries (`find`/`aggregate`) and read-only file streaming (`tar -T -` / `cat`). Never writes, modifies, or restarts any service or file on source servers.
2. **Zero Hardcoded Credentials**: All hosts, usernames, and passwords MUST be provided via runtime environment variables:
   - Source A (`qycode`): `QYCODE_HOST`, `QYCODE_USER`, `QYCODE_PASS`
   - Source B (`truing-code`): `TRUING_HOST`, `TRUING_USER`, `TRUING_PASS`
   - Target (`智竞学堂 V2`): `TARGET_HOST`, `TARGET_USER`, `TARGET_PASS`, `API_BASE_URL`, `ADMIN_USER`, `ADMIN_PASS`
3. **Smart Disk Guard (`disk_guard.py`)**:
   - SHA-256 content-addressed **hardlinks** (`os.link`, NEVER symlinks — fully compatible with `hydro-judge`'s `.resolve().relative_to(td_path)` boundary check) stored under `/data/testdata/_blobs/<sha[:2]>/<sha>`.
   - Caps abnormally large `.in`/`.out`/`.ans` files (default `1 MB` core/exam, `512 KB` B-tier bulk CF) and retains evenly sampled representative testcases (`<= 15` core/exam, `<= 10` bulk CF), always preserving at least 1 valid pair and cleanly rewriting `config.yaml`.
   - Enforces a live free-disk safety floor (`>= 18.5 GB` free on `/`).
4. **Copyright & Anti-Leakage Guards (`auto_tagger.py`)**:
   - Flags all `AcWing`-tagged problems with `copyright_status = "review_required"` and caps them at `quality_tier = "B"` (never auto-selected as S-tier course examples or student adaptive push).
   - Overlays ONLY `qycode`'s self-authored Phase 0/1 `语法基础` (`YFJCT*`) chapter packs onto matching Phase 0/1 nodes; keeps Phase 2–5 lessons 100% original from `packages/shared-specs/v2/curriculum_v2.json`.
   - Marks all problems belonging to mock contests (`qycode` 38 contests + `truing-code` `ceshi`/`xinceshijuan` diagnostic exams) with `usage_pools = ["exam_reserved"]` so adaptive practice never leaks mock exam problems.

## Usage

```powershell
# 1. Dry-run: 100% read-only extraction + CF Official API enrichment + 68-node coverage & disk projection
python -m scripts.migrate_oj.run_migration --dry-run --work-dir C:\temp\migrate_staging

# 2. Live execution onto deployed V2 server (idempotent re-runnable)
python -m scripts.migrate_oj.run_migration --execute --work-dir C:\temp\migrate_staging

# 3. V3 Reorganization, 68-Node Rich Courseware Sync & Hard Quota Enforcer (dry-run / live)
python -m scripts.migrate_oj.reorganize_v3 --dry-run --manifest C:\temp\migrate_staging\migration_manifest.json
python -m scripts.migrate_oj.reorganize_v3 --execute --manifest C:\temp\migrate_staging\migration_manifest.json

# 4. V4 Anti-AI-Slop Human-Teacher 68-Node Courseware Sync & 68 Styled .pptx Rebuilder
python -m scripts.migrate_oj.sync_v4_courseware --dry-run
python -m scripts.migrate_oj.sync_v4_courseware --execute
```

## V3 Reorganization Guarantees (`reorganize_v3.py`)

- Archives legacy V1 OI placeholder stubs (`oi-a-plus-b`, `oi-binary-search`, `oi-knapsack-01`, `oi-shortest-path`, `oi-cspj-prelim`, `oi-gesp-diag`) and inferior exact-title duplicate migrated problems while preserving `exam_reserved` anti-leakage and `232` AcWing `copyright_status = "review_required"` quarantine.
- Cleans legacy display titles (strips numeric chapter prefixes like `1-4 `, `29-10 `) and normalizes all `source_series` into the 12 V3 authoritative lowercase series (`ccf_gesp`, `ccf_csp_j`, `ccf_csp_s`, `ccf_noip`, `atcoder_abc`, `atcoder_edpc`, `cses`, `usaco`, `codeforces`, `joi`, `classic_original`, `mock_exam`).
- Calibrates CCF GESP 1–8, CSP-J/S T1–T4, NOIP, and Provincial OI ratings & phase placements, and maps `oi_objective` papers cleanly across Phases 0–3 for all 4 real mixed diagnostic presets.
- Enforces the hard 68-node floor: **68/68** canonical nodes have `>= 2` clean S/A-tier `role="example"` problems (with complete 6-part analysis) AND `>= 10` (target `>= 12`) clean non-archived non-`exam_reserved` `role="practice"` problems across T1–T4.
- Syncs all **68** commercial 10–14 slide courseware packs (`packages/shared-specs/v3/courseware_68_rich.json`), persists Hydro testdata via POSIX hardlinks (`SYMLINKS=0`), and calls `POST /api/v1/admin/lessons/batch-build-pptx` to pre-build all 68 styled 16:9 `.pptx` decks.
