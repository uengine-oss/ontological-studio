# Tutorial screenshots (English)

`capture.js` retakes the screenshots of the English tutorial (uengine.org/en/docs/ontological-studio, homepage
repository `en/docs/ontological-studio/img/`, chapters in `tools/os-docs/src-en/*.md`) in the app's English
mode — every image except the `demo-*` ones, which come from the demo recordings. It starts the app from source
(`electron .`, so `runtime/` must be built) with `ONTOLOGICAL_STUDIO_LANG=en` on a new data folder (seeded with
the English sample set), walks the tutorial's steps in chapter order and saves each screen under its tutorial
name: `DEMO_USER_DATA=<new folder> SHOTS_OUT=<homepage>/en/docs/ontological-studio/img
SHOTS_KO=<homepage>/docs/ontological-studio/img node capture.js` (`SHOTS_KO`, the Korean originals, gives each
output the same pixel size; `SHOTS_CHAPTERS=ask,actions-run` reruns only some chapters on the same data folder).
The steps that need the agent — the natural-language query, asking, plan/approve/execute/cancel, the dashboard
proposal and the code app — wait for it, so a full run takes 10–20 minutes. Raw PNGs and `capture/report.json`
(the Korean still on each screen, and what `translate.js` could not translate) go to `capture/`; add a missing
string with `python3 scripts/i18n-add.py '<Korean>' '<English>'` and retake.
