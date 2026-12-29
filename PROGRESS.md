# PROGRESS
<!-- Active-task checkpoint, not a diary. Keep under 600 words. Update in place; do not append logs. One active effort per file: preserve a different still-open task. Link to files/sources; never paste code, secrets, or full logs. -->

## Status
active — PR #15 open; fixing Linux CI fixture before merge.

## Goal
- **Objective:** Managed llama-server creation can browse a chosen local GGUF directory (including cached snapshots and split models), choose an existing file without downloading, or explicitly authorize a Hugging Face download into a selected directory.
- **Verify:** Synthetic directory and API tests, all Python/JS checks, scoped diff/security audit, hosted PR CI and published release.
- **Scope:** Feature branch from `origin/master`; no real model content or local paths in tracked files; preserve the dirty main checkout and never move/delete downloaded models.

## Decisions
- Existing Hugging Face cache uses `models--org--repo/snapshots/<revision>/...`, with first-of-N shards inside a quant subdirectory. -> Scan filenames only, and select first shard for local `--model`.
- llama.cpp resolves downloads through `LLAMA_CACHE` first. -> Set it on the child process only, using a chosen model directory or project-root `AI_MODELS` fallback; no global environment changes.
- Browser cannot supply a server-side absolute path through an upload chooser. -> Provide an authenticated, bounded server-side folder browser alongside editable absolute path input.

## Key files / sources
- `llama_server_controller.py` — validation, bounded discovery, argv and process environment.
- `app.py` — encrypted definitions and authenticated model/folder discovery routes.
- `templates/index.html`, `static/js/site.js`, `static/css/llm-servers.css` — model source chooser and folder browser.
- `tests/test_llama_server_controller.py`, `tests/test_app.py` — synthetic coverage.
- https://github.com/ggml-org/llama.cpp/blob/master/common/hf-cache.cpp — `LLAMA_CACHE` lookup.
- https://github.com/ggml-org/llama.cpp/blob/master/src/llama-model-loader.cpp — first split loading.

## Done (verified)
- [x] Inspected cache directory names and first-shard structure, without opening model content — Verified by: bounded directory listings.
- [x] Established clean branch from current `origin/master` — Verified by: worktree creation at merged PR #14 commit.
- [x] Implemented authenticated, bounded local folder/model discovery, first-shard selection and optional projector; existing HF definitions fail closed until download consent, and authorized downloads set child-only `LLAMA_CACHE` — Verified by: 47 synthetic Python tests and browser selection in an existing model library (metadata only, no launch/download).
- [x] Protected project `AI_MODELS` from Git, release package and updater; updated README and architecture contract — Verified by: release tests and scoped diff review.

## Failed / blocked (do not repeat)
- First hosted CI run failed because the existing CRUD test supplied a Windows-only cache path, which fails the new absolute-directory validation on Linux. The fixture now uses the synthetic test directory; rerun CI after push.

## Next
1. Verify the cross-platform test fix, push the existing PR branch, and confirm hosted CI.
2. Check automated merge/release outcome and close the checkpoint with evidence.
