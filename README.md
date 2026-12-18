# Unseen Ledger: Shorts pipeline

Faceless YouTube Shorts about the money behind everyday businesses. Everything is free: code-drawn graphics
(cairo + Twemoji, CC BY 4.0), Kokoro narration (open model), ffmpeg, GitHub Actions.

- `ledger/` is the renderer (built on the Gus Asks Why engine). `ledger/topics/ledger.py` holds the Unseen Ledger
  look and its scene types: l_hook, l_brand (channel opener), l_bars, l_cards, l_flip, l_stats, l_split, l_payoff.
- `ledger/scripts/<id>.json` is one Short: narration lines per scene, on-screen text, sources. Every number said
  must be on screen; the renderer refuses scripts whose visuals don't match the narration.
- Each render runs a sync check (visuals appear when the words are said), a layout check (no overlaps, nothing under
  the Shorts buttons), then `ledger/gate.py` (under 60 s, loudness, no black frames, steady 30 fps, A/V same length).
- `.github/workflows/unseen_ledger.yml` renders the next script without an upload record every day at 5 AM ET, and
  on any push to `ledger/scripts/`. It uploads PRIVATE with the `YT_TOKEN_UNSEEN_LEDGER` secret
  (`shorts/upload_short.py`, refuses if the token is for another channel) and records it in `ledger/uploads/`.
  Making a video public is a manual step in YouTube Studio.

Local test: `cd ledger && python make_short.py scripts/ul001_costco_hot_dog.json --out /tmp/out --layout-check`
