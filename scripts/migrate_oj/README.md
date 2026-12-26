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
```
