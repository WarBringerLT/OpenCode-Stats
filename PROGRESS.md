# PROGRESS

## Status
complete — README expanded, prompt restored, and four real-site AMOLED/neon-lime screenshots captured and verified; ready for PR.

## Goal
- **Objective:** Restore the copy-paste AI-agent installation prompt, give the README useful feature depth, and replace misleading concept art with screenshots of the actual signed-in site in AMOLED/neon-lime.
- **Verify:** Screenshots come from the owner's real dashboard with explicit approval to show real stats; README links/anchors and image paths resolve; diff stays within docs/assets.
- **Scope:** README, screenshot assets, removal of superseded concept hero, and this checkpoint. Keep focused installation/mobile guides intact.

## Decisions
- Fresh branch `feat/readme-real-screenshots` from `origin/master`, separate from unrelated user changes.
- Owner rejected synthetic/demo data. Demo server and data were removed; captures come from the authenticated live dashboard.
- Owner explicitly approved showing real usage figures and project/model names in the public README screenshots.
- Screenshots are cropped from browser captures only; snowfall was temporarily disabled for clarity and the original browser preference restored.

## Key files / sources
- `README.md`, `INSTALL.md` — overview and canonical install procedure.
- `docs/architecture.md` — privacy, theme and feature contract.
- `docs/assets/` — public screenshots.

## Done (verified)
- [x] Live site reachable but requires login — browser showed the sign-in screen; user needs to authenticate.
- [x] Isolated screenshot worktree clean at creation — `git worktree add` from `origin/master`.
- [x] README expanded to restore the original AI-agent prompt and feature explanations — current draft in `README.md`.
- [x] Four live captures reviewed — Overview, activity/calendar, Models & tokens, and LLM server cards; no demo values or raw prompts.
- [x] Relative links and anchors valid in 11 Markdown files — `python docs/.art-source/check_links.py`.
- [x] PNGs parse, sizes reviewed, no embedded metadata — Pillow `Image.open` and `.info`; `git diff --check` clean.

## Failed / blocked (do not repeat)
- None. Actual usage figures and model/project names are in these images with the owner's explicit public-README consent.

## Next
None — complete.
