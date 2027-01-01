# Engine ownership and offline evidence

## System at a glance

NOUS is a local-first game, not a hosted service. The streamer owns the
session and trained-model weights. The viewer sees only projected game events.

```mermaid
flowchart LR
  TW[Twitch messages] --> AD[Input adapters]
  SIM[Labelled simulation or recording] --> AD
  CT[Private local controls] --> Q[Typed command queue]
  AD --> Q
  Q --> OW[Single session owner]
  OW --> MOD[Local model backend]
  MOD --> OW
  OW --> REC[Local score and replay records]
  OW --> PRO[Public presentation]
  PRO --> VIEW[Snapshots and WebSocket overlay]
```

| Boundary | Source | Responsibility |
|---|---|---|
| Entry point | `cli.py`, `server/experience.py` | Choose the recording, simulated or live source; stop the previous owner |
| Input adapter | `twitch/`, `sim/`, `engine/commands.py` | Normalize commands; preserve source labels |
| Runtime | `server/session.py`, `engine/` | Sole owner, game rules, fairness, bounded command queue |
| Inference | `model/`, `concepts/` | Local-only model interface, fitted-library integrity |
| Presentation | `server/presentation.py`, `server/state.py`, `server/app.py` | Project hidden information, publish fresh snapshots; no game rules in UI |
| Storage | `server/leaderboard.py`, `replay/` | Local atomic score persistence, explicitly labelled recordings |
| Browser | `overlay/` | Welcome, private controls and fixed-aspect OBS stage; no model credentials |
| Verification | `tests/`, `research/`, `docs/REAL_MODEL_RESULTS.md` | Regressions, frozen research evidence, explicit scope |

## Runtime guarantees and limits

| Situation | Contract |
|---|---|
| Control command arrives while the bounded queue is full | Reject with HTTP 503 and Retry-After; no queued status is returned |
| Control requested while the server is stopping | Reject instead of promising a future action |
| Successful control request | HTTP 202 means queued, not applied; game owner applies at its boundary |
| Slow overlay | A bounded per-client queue protects the event stream; the client must reconnect for a new snapshot |
| Expired viewer cooldown | Discard the expired timestamp record; weighted totals decay independently |
| Uncapped fully active contest | Neutral has exactly zero mass, independent of Python summation implementation |
| Missing trained-model installation | Use explicitly labelled recorded demo; never silently claim real inference |

The native model cannot be stopped in the middle of arbitrary blocking
inference by the Python event loop. A model worker or process isolation
would be required for a hard deadline. Queue limits and local persistence
are not production availability or audience-scale guarantees.

One `Session.events()` task owns the engine. Chat, local controls and mode requests enqueue frozen typed commands (`Push`, `SetMode`, `Control`, `Guess`, `Rank`). The owner drains them at safe boundaries; model execution remains on one worker. A second consumer is rejected. Public mixer properties and `hold()` replace external access to implementation state. Producer failures log a generic diagnostic, emit the existing `connection` event with error status, and restart with bounded backoff. The overlay restores connection state from snapshots.

## Local model and library

Explicit setup pins the upstream [Qwen revision](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/tree/7ae557604adf67be50417f59c2c2f167def9a775)
to `7ae557604adf67be50417f59c2c2f167def9a775`. Runtime still reads local files only.
This does not establish that a historical report used that exact checkpoint:
the reported library includes its digest but does not record the checkpoint commit.
Custom local model folders remain the owner's responsibility.

The trained backend accepts the supported Qwen2.5 identifiers or a locally provisioned path. Transformers loads local files only, on CPU by default (`NOUS_DEVICE` can override it). Setup, Connect and `nous run` share `~/.config/nous/model`; `NOUS_MODEL_PATH` or the CLI model-path option can choose another local folder. The committed `library/nous-fitted.npz` is the default, with a saved `~/.config/nous/concepts.npz` taking precedence. Hook outputs use zero-based layers: injection 16, defender 17, readout 20, additional probe 22. Prefill and subsequent positions receive the same injection policy; absolute position zero is excluded from modification and text statistics. Zero injection bypasses arithmetic, preserving logits exactly. TinyBackend keeps a shorter equivalent architecture for CI.

The others library uses the unit difference between each concept mean and the mean of the other concept means. Injection strength is alpha times the configured median norm times the saturating dose curve. The CLI defaults to the supplied norm reference, which is explicitly recorded as configured rather than newly measured. War shares remain capped; evaluation uses a forced target and a beta ceiling of one. Legacy neutral libraries remain loadable for compatibility, without representing current real-model acceptance.

Library files cover every numeric array, configuration and provenance field with a content hash, including optional calibration, independent alarm thresholds and fitted readout arrays. Loading verifies derived arrays as well. Atomic replacement prevents partial writes. PCA uses unit readout directions, deterministic signs and normalized axes. Alias/stem matching is case-insensitive and bounded by words.

## Readout and alarm are separate

The 12-token readout window ranks all concepts. Calibrated cosine z remains the signal field and alarm input. A fitted shrinkage LDA uses concatenated answer means at layers 16, 20 and 22 for labels, answer colours and reveal. Its validation split selects shrinkage; its test split is never used for fitting. Families, seeds and normalized generated-text hashes must be disjoint across partitions. Stored classifier and data provenance allow independent reruns.

The clamp uses neutral 97th-percentile projection thresholds on all directions. Detection instead uses fresh 99.5th-percentile projection thresholds or calibrated z at least four, requiring eight consecutive tokens attributed to one concept. Task-named concepts are exempt. Private detector statistics can be evaluated in either immune setting; public tamper reports require immune on. The old three-token monitor remains only for legacy compatibility tests, not runtime decisions.

## Public secrecy and recording

The server always creates a strict presentation projector from the complete concept catalog. Each hidden round uses a fresh cryptographic permutation to opaque identifiers and an unrelated layout. Token signal map keys, pushes, shares, guesses, tamper reports and user-controlled names are projected. Text is buffered to word boundaries with a lookbehind so multi-token words and multiword aliases are masked before publication. Reveal publishes the alias map and true coordinates.

Snapshots use the same projection and clear previous answer/history metadata when entering a hidden round. Leaderboards expose only viewer ids, names and points while hidden; faction boards wait until reveal. Fixed schema keys are retained, so secrecy assertions inspect semantic values and semantic map keys rather than treating a schema word as leaked content. Complete blind-round tests independently inspect recorded socket frames, API snapshots and boards.

Raw recording rows for a hidden round stay in memory until reveal. Cancelled or incomplete hidden rounds are discarded. Completed revealed rounds retain the private plan required for engine replay. These local recordings may contain chat and should be shared deliberately. Development fixtures are served only when explicitly enabled.

## Points and persistence

A round distributes a bounded push budget using measured answer concept hits, faction dose share and each viewer's accepted dose share. Push and guess cooldowns, per-round attempt limits and an individual point cap prevent repetition from outranking a first correct guess. Guess awards decrease with correct-guess order. A successful moderator immune catch requires attribution to the actual target. Both current-stream and all-time viewer/faction totals are written with a temporary file, fsync and atomic replacement. A killed writer leaves the prior valid file. MVP cards and reveal boards use the existing round event schema. Rank replies and MVP announcements use the existing rate-limited chat sender.

## Evaluation evidence

`nous eval` runs the real backend and Generator with matched prompts/seeds, independent embedding thresholds and saturated forced-target input. It records vector/library/git hashes, hardware, trial text hashes, raw trial measurements and throughput. Every metric includes its valid sample count, concept cluster count, a seeded concept-cluster bootstrap interval, and an additional Wilson interval where appropriate. JSON metric order matches the generated Markdown columns.

The held-out comparison evaluates old and v4 labels on the same unseen-template examples. Evaluation rejects fitting-family/seed reuse and overlap with stored text hashes. Missing v4 arrays produce unavailable results. Task retention is a lexical-anchor/repetition proxy, not a human judgement of relevance; embedding hit is a thresholded local-model text projection, not an independent semantic judge. These definitions limit comparison with externally supplied benchmark figures.

This checkout includes a hash-verified fitted v4 library, but no trained model weights or private training corpus. [Streamer-reported CPU checks](REAL_MODEL_RESULTS.md) report top-1 94.2% (91.7–96.4% across-concept interval) and top-3 96.1% (94.2–98.1%) on 360 held-out answers across 30 concepts, plus 192/192 idle abstentions and 320/320 pushed labels after cutoff calibration. Earlier-library detection checks reported 0/20 clean false alarms and 20/20 pushed answers caught; those checks were not repeated on the final library. These supplied checks were not independently rerun here and do not complete the preregistered study. The 24 pack concepts remain experimental and untested on the real model.

Deterministic mock, synthetic vectors and random-init TinyBackend runs remain labelled TINY MODEL / CI and establish plumbing only. Real acceptance tests still require local weights and explicit opt-in. Human relevance, throughput, Windows execution and a real audience remain unverified. The [research report](paper.md) retains its unrun grid separately from the reported checks.


## NOUS fairness completion

Answer scheduling freezes the applied faction for the answer. Pushes still update live doses and the ticker while it runs, but their point credit waits for the next round; original arrival times govern cooldowns. Only a faction actually applied during the answer can receive its measured text-hit award, so an incidental Neutral mention earns no contribution points. Each accepted push is credited once. Experimental schedules continue to credit input in the window it can affect.

An Attack comparison is one scoring round. Measured hits accumulate across OFF/ON panels; the result and MVP are finalized once after ON, allowing the live moderator's attributed catch to earn its award. Local control actions receive no viewer catch award, and attribution expires at the round boundary. Queued guesses are processed before finalization so eligible correct viewers receive decreasing awards; a guess rejected by the cooldown or attempt limit cannot win the round.

Leaderboard schema two persists current-stream totals and the stream id as well as all-time totals, with the same atomic replacement. Reopening resumes the saved stream; an explicit new `NOUS_STREAM_ID` starts fresh stream totals while preserving all-time points. Version-one stores migrate without discarding their all-time data. The public API still exposes only viewer/faction rows with ids, names and points, with faction rows hidden before reveal. Snapshot rendering restores MVP/reveal boards, and blind mode hides them.

Fitted v4 labels now use the same answer/window mean as optional readout colours. Original per-token cosine/z fields remain intact for the detector and chart. An end-to-end synthetic test deliberately makes v4 and cosine disagree and verifies that colour/reveal follow v4 while alarm attribution follows cosine. This verifies separation, not the supplied trained-model accuracy.
