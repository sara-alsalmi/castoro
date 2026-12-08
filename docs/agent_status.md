# MOC agent - status

First complete version (M0-M7), plus M8: the agent behind the viewer's Castor chat panel. Nothing is committed; the engineer reviews and commits.
Design: `docs/agent_design.md`. Code: `agent/`. Outputs: `outputs/agent/` (git-ignored).

## Done

| milestone | what | tests |
|---|---|---|
| M0 | design doc: architecture, state machine, diff format, tools, missing-data flow, card JSON Schema | `test_m3` checks the doc copy matches the schema file |
| M1 | `agent/tools`: pipes (Darcy-Weisbach, Swamee-Jain, B16.5 rating), pumps (operating point, NPSH, min flow), valves (Cv, fail position, check valves), tanks, air cooler (e-NTU), instruments (range, set points, ISO 5167 orifice), relief, units | `test_tools.py` (hand-calculated references) |
| M2 | `engineer` added to the schema source enum (schema_version stays 1.0); sandbox per CR; RFC 6902 patch with `test` ops; line tracing; affected area (networkx) bounded by closed valves, tanks, vessels, line ends, off-page connectors | `test_m2_sandbox.py`; all 13 graphs still pass `validate_graph.py` |
| M3 | orchestrator + CR state machine; one data request card per CR (JSON, `agent/schemas/data_request_card.schema.json`); answer validation (units, ranges, curves, gauge/absolute, Arabic digits and choices); JSONL logs; report verifier; reports; PSSR list | `test_m3_orchestrator.py` |
| M4 | main scenario "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in" with ScriptedClient: create, two corrections (diff rebuilt), confirm, one card (6 in size and real length asked), answers (one by LLM tool, one invented value refused), checks re-run, approve -> `open100_7_v1.json`, reject, second approval chained on v1, conflicting CR refused | `test_m4_scenario.py` |
| M5 | like-for-like MOV 2111 fast path (no card); close MOV 2111 (fail position, deadhead for the feeding pumps, design pressure, thermal relief, tank level, what-if); Arabic scenario end to end; tag variants (space, hyphen, underscore, case, Arabic digits); near-miss tag asks "did you mean" | `test_m5_scenarios.py` |
| M5b | smoke test over all 13 graphs (pump discharge resize, else valve close) up to the card; grep test: no tags, node ids or sheet names in agent code | `test_m5b_generality.py` |
| M6 | `agent/settings.py` (environment first, then `agent/.env`; key never shown); `AnthropicClient` (official SDK, model from `ANTHROPIC_MODEL` only, server-side fallbacks tried once then plain Messages API, refusal and max_tokens handling) | `test_m6_llm.py` (fake SDK; one live test runs only with `ANTHROPIC_API_KEY`) |
| M8 | `agent/server.py` (local HTTP on 127.0.0.1:8765, one agent per sheet, global CR numbering; health, example requests built from the sheet's graph, chat with `lang`, reset, card display labels in English and Arabic); viewer: `npm run dev` starts the server (Vite proxy `/api/agent`), bilingual Castor panel (EN / ع, right-to-left in Arabic), card as a form (rows, unit suffix, groups, details on demand, segmented choices, browser validation, collapse when complete), CR action buttons, docked panel on wide screens | `test_m8_server.py` (both languages) |
| M7 | `agent/speech`: SpeechInput, NoSpeech, FakeTranscriber, WhisperLocal (optional faster-whisper, no download); normaliser (Arabic/English numbers, units, spelled tags); voice turn: record until Enter, show transcript, fix fuzzy tags, send / edit / cancel; raw and confirmed text logged as separate events; CLI `--voice` | `test_m7_speech_cli.py` |
| M9 (Part A) | quick check (at most 3 fields) then deep checks on deterministic triggers (`agent/data/triggers.yaml`: pump operating point, NPSH, deadhead, flange rating, thermal relief, tank level, instrument range); close valve uses a graph path search; NOT RUN with a reason (never PASS, does not block approval, "Checks not run" in the report); plant data store (`outputs/agent/plant_data/<plant>.json`, survives a rejected CR, `S1 = value`); off-page connectors listed; short replies with Details, diff after a correction, no internal ids; demo data labelled everywhere | `test_m9_quick_deep.py` (18 tests), updated `test_m3`, `test_m4`, `test_m5`, `test_m8` |
| M10 | Claude mode end to end: number guard on Claude's own text (`agent/core/guard.py`), metering (`agent/core/metering.py`), API failure -> one line + offline answer, prompt caching, history trim; short replies (one line per value with Change, assumptions with one click, one line per check, Details for formulas and sources); missing new size asked in a card; browser voice (hold or tap the mic, server Whisper or browser speech recognition, never sent by itself); calm Review mode (one card, one part at a time, 3D swap preview) | `test_m10_claude_short.py` (17 tests), `test_m8` (transcribe, normalize), `test_m7` (Arabic compound numbers) |
| M9 (Part B) | drawing confidence: fixture graph, `alternatives` in the graph schema, confidence gate before confirm, `POST /api/agent/review` (correct / fix / undo, log, new graph version), `GET /api/agent/graph`; viewer: red / amber outlines, Confidence toggle, review bar, Review mode, Castor "Review now" | `test_m9` (fixture, gate, review, connection ends), `test_m8` (fixture served by exact id only, review endpoint, chat on fixture) |
| M16 | core screening by default (`agent/data/triggers.yaml` `scope.mode: core`): resize = line velocity and pressure drop + pump operating point; close valve = pump deadhead; open valve = line check (run-out shown as not calculated); like-for-like = no data. Other checks that apply are listed in the report under "Not covered by this screening" (never a result row). Plant data form once per sheet (`agent/core/plantform.py`, `GET/POST /api/agent/plant`, viewer "Plant data" in the Castor header): fluid, each pump's curve and duty values, its discharge line flow, length and elbows; a later change asks only what is empty. A demo approval says the twin is not updated; an old size stated by the engineer is shown as the engineer's | `test_m16_core_scope.py`; `test_m15` on the core flow; older modules run in full scope (`conftest._scope`) |

Test run (repo root, no key): see "Last test run" below.

## Scope: core screening and future work (M16)

Core (runs by default): line velocity and pressure drop, pump operating point, pump deadhead on a closed valve,
equipment identification when the type is unknown. `scope.mode: full` in `agent/data/triggers.yaml` turns the
rest back on (all tested).

Future work (in the code, off by default, listed in the report when they apply): motor power, NPSH, instrument
range and set points, control valve capacity, orifice plates, tank level, fail position, flange rating, thermal
relief, check valves on parallel pumps. Outside Castor entirely: HAZOP / PHA, PSSR execution, multi-person
approval, temporary changes and close-out, analysis beyond off-page connectors, surge / water hammer.


## Last test run (2026-12-07, M10)

- `python -m pytest` (repo root): 173 passed; `python -m pytest -m api` (live key): 1 passed.
- `npx tsc --noEmit -p .` and `npm run build` in `simulation/viewer`: clean (Vite warns only about bundle size).
- Health: `GET /api/agent/health` -> `"mode": "claude"`, model `claude-sonnet-5-5`.
- Browser, sheet 7 with Claude: English resize (CR-019), Arabic resize (CR-020), close MOV 2111 (CR-021):
  short confirmation, values one per line with Change, checks one line each; vague "make the pumps safer"
  gets one short question and no CR; "what is the weather" gets "I can only help with changes on this P&ID.";
  "Reduce the discharge line of ACW-PU-211A" (no size) shows the size card, choosing 4 in opened CR-022.
- Voice (dev flag `?fakeMic=1` + `takween-agent-fake-stt` server): recording state, Stop, text normalised
  into the box ("... from 6 in to 4 in"), not sent until Send, mic icon on the sent message, card CR-023;
  Esc cancels a recording; read-aloud toggle off by default, kept in localStorage.
- Review (`?fixture=confidence`, light and dark): neutral bar "8 parts to confirm", thin blue outlines,
  one card with P&ID crop, "Read as" swap (vertical -> horizontal tank, camera kept), Confirm (Enter),
  "Saved. Undo" then the next part after 4 s, Undo, Skip (N), All list, Esc closes and restores Properties
  and the P&ID minimap; Castor "Review now" on CR-024 opens "8 parts in this change to confirm".
- Every test CR was rejected (CR-016 to CR-024). Every review fix made in testing was undone, plus four
  older fixture fixes from an earlier session (11:51) that were still active; the review log keeps all rows.
- Screenshots: `outputs/agent/ui/` (`claude_*`, `voice_*`, `review_*`).

## Claude run, 2026-12-07

From `outputs/agent/logs/metering.jsonl` (one row per engineer message; token counts and times only, no
message text, no key, no headers). Cost is approximate: Claude Sonnet 5.5 at $2 / MTok input, $10 / MTok
output, $0.10 / MTok cache reads (claude-api skill, `shared/models.md`), cache writes at 1.25 x input =
$2.50 / MTok (5-minute cache, `shared/cost-optimization.md`); check against the Anthropic pricing page
before quoting. "reply shown": `deterministic` = the tool's own text, `claude` = Claude's text (passed the
number guard), `guarded` = Claude's text hidden because it had a number not in any source.

| time | CR | lang | calls | input | output | cache read | cache write | first reply ms | total ms | reply shown | approx. cost |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 21:28 | CR-017 | en | 2 | 2839 | 263 | 5202 | 0 | 1785 | 3748 | deterministic | $0.0088 |
| 21:31 | CR-018 | en | 2 | 2839 | 259 | 5202 | 0 | 1926 | 3910 | deterministic | $0.0088 |
| 21:32 | CR-019 | en | 2 | 3942 | 234 | 5202 | 0 | 2026 | 3515 | deterministic | $0.0107 |
| 21:34 | CR-020 | ar | 2 | 13267 | 295 | 5202 | 0 | 1814 | 3719 | deterministic | $0.0300 |
| 21:35 | CR-021 | ar | 2 | 21017 | 139 | 5202 | 0 | 2486 | 4015 | deterministic | $0.0439 |
| 21:36 | - | en | 1 | 11642 | 49 | 2601 | 0 | 1162 | 1162 | guarded | $0.0240 |
| 21:36 | - | en | 1 | 11730 | 16 | 2601 | 0 | 4583 | 4584 | claude | $0.0239 |
| 21:40 | - | en | 1 | 4 | 43 | 2601 | 108 | 1410 | 1411 | claude | $0.0010 |
| 21:40 | - | en | 1 | 4 | 125 | 2709 | 94 | 1843 | 1843 | claude | $0.0018 |
| 21:41 | - | en | 1 | 4 | 85 | 2601 | 120 | 2336 | 2346 | deterministic | $0.0014 |
| 21:41 | CR-022 | en | 2 | 6 | 216 | 5585 | 4836 | 2032 | 4190 | deterministic | $0.0148 |
| 21:42 | CR-023 | en | 2 | 6 | 301 | 15261 | 5241 | 5117 | 6867 | deterministic | $0.0177 |
| 21:56 | CR-024 | en | 2 | 6 | 225 | 2718 | 5418 | 2180 | 4860 | deterministic | $0.0161 |

13 requests, approx. $0.203 in total, $0.0156 per request on average.

The first five rows ran before prompt caching of the conversation and history trimming were added (input
grows with the conversation: 2.8k -> 21k tokens); after them, input is a few tokens per call and the rest
is read from cache. The "guarded" row is the vague-request case before the fix (Claude named tags that the
guard did not yet count as sources); after the fix the same request shows Claude's one-line question.

## Sheet 7 resize: fields asked

"Reduce the discharge line of ACW-PU-211A from 6 in to 4 in", fresh plant store (browser, 2026-12-07):

| | quick card | deep card(s) | typed by the engineer |
|---|---|---|---|
| without demo data | 3 (design flow, line length, fluid) | 4 (pump curve, static head, minimum continuous flow, required flow); a further deep card (range, set points, suction pressure, liquid height, suction loss: 6 fields) only if the pump result moves the operating point by more than 10 % | 7 (or 13) |
| with "load demo data" | filled by the demo (3) | filled by the demo (4) | 0 (two clicks; CHECKED: C01, C02 PASS, C03 NPSH and C04 instrument NOT RUN with reasons) |
| next CR on the same sheet | 0 (flow, length, fluid shown as stored S1-S3, changeable) | only values not stored yet | only what is new |

With the values typed in the browser test (300 m3/h, 40 m) the quick check failed on velocity (10.1 m/s above
the API RP 14E limit 3.86 m/s) and asked the 4 pump fields; the CR was rejected.

## What vision / OCR must provide for Review mode

Today's sheet graphs come from dataset reference labels and carry no confidence, so nothing is outlined or
listed for them, and the Upload path only hash-matches the 12 OPEN100 sheets (no scores). For Review mode to
work on a new drawing, the reading stage must write, per value (node `subtype` and `tag`, edge `polyline_px`
ends and `nps`): `confidence` (0-1, the model's own score), `source: "model"`, `method` (model and version),
and when available `alternatives` (next-best classes, tags or sizes; for a connection, the alternative
`{from, from_port, to, to_port}`). Every node needs `bbox_px` on the sheet image (used for the P&ID crop and
fly-to). Thresholds stay in `agent/data/triggers.yaml` (`confidence:`).

## Test fixture

`agent/tests/fixtures/fixture_confidence_open100_7.json`, made by `make_confidence_fixture.py` from sheet 7:
11 values with made-up confidence (method "test fixture: made-up confidence, not a model output", plus a
`repairs` entry), two high values that must not be listed. It is served only for its exact id, opened with
`?fixture=confidence` (dev only), shown as "Test fixture" in the picker, never in `public/graphs/index.json`,
and its plant id is `fixture_confidence_open100_7` so it never mixes with sheet 7 plant data.

## How to run

```
.venv\Scripts\python.exe -m pip install -r agent/requirements.txt      # or: uv pip install --python .venv/Scripts/python.exe -r agent/requirements.txt
.venv\Scripts\python.exe -m pytest                                      # from the repo root
.venv\Scripts\python.exe -m agent.cli --graph simulation/data/graphs/open100_7.json --offline          # chat
.venv\Scripts\python.exe -m agent.cli --graph simulation/data/graphs/open100_7.json --offline --demo   # main scenario
```

Chat: type a change ("Reduce the discharge line of ACW-PU-211A from 6 in to 4 in", "Close MOV 2111",
"Replace MOV 2111 like for like, same type, size, pressure class, materials and fail position"), then
`confirm`, a correction (`correction: 3 in`), card answers (`F01 = 80`, one per line, empty line ends the
block), `status`, `card`, `approve`, `reject`, `quit`. Arabic works the same (`أؤكد`, `اعتماد`, `رفض`).

The `--demo` script is `agent/examples/demo_main.txt`. Its card answers are illustrative test values typed
in the role of the engineer, not plant data; they are logged under "demo engineer (illustrative values)".

Example outputs (from the demo plus a piped chat session) are in `outputs/agent/`:
- `logs/CR-001.jsonl` (main scenario), `CR-002.jsonl` (like-for-like, approved), `CR-003.jsonl` (close MOV 2111, rejected)
- `reports/CR-001.md`, `CR-002.md`, `CR-003.md`
- `graphs/open100_7_v1.json` (+ `.meta.json` with the patch), `open100_7_v2.json` (v1 + CR-002); both pass `validate_graph.py`
- `sandbox/CR-00x.json`, `.patch.json`; `demo_transcript.txt`, `repl_transcript.txt`

## On the website (Castor)

1. `npm --prefix simulation/viewer run dev` (or the `takween-viewer` launch config). It starts
   `python -m agent.server` from the repo `.venv` unless one already runs on port 8765.
   `TAKWEEN_AGENT=off` skips it, `TAKWEEN_AGENT=offline` forces offline mode.
   The server alone: `.venv\Scripts\python.exe -m agent.server [--offline] [-v]`.
2. Open a sheet, click Castor. The header says `Claude (<model>)` or `offline (rule-based)`. On screens at
   least 1180 px wide the panel docks to the right edge and the 3D view narrows, so the model stays visible.
3. Type a change or click an example (built from the sheet: the tag, or type and id when an item has no
   tag, e.g. "Close gate valve (<id>)"); use the buttons under the chat (Confirm, Correction, Approve,
   Reject, Status). They send the same commands in both languages (`confirm CR-xxx`, ...).
4. Language switch `EN / ع` in the Castor header (the rest of the viewer stays English):
   - default: the browser language; it switches to Arabic by itself when the engineer writes Arabic;
     the choice is kept in localStorage (`takween.castor.lang`);
   - every `/chat` and `/suggest` request carries `lang`, so replies, cards and example requests come back
     in that language; in Arabic the panel is right-to-left, while tags, units, numbers, code and English
     lines stay left-to-right; check tables keep the same rule (headers and verdicts translated);
   - Arabic text uses Readex Pro (already bundled), then the system Arabic font.
5. Data request card form:
   - one row per field: short label ("ACW-PU-211A design flow") and the input (label left in English,
     right in Arabic); the unit is a suffix inside the input; number fields use `inputmode="decimal"`;
   - rows are grouped under the item tag when the card covers more than one item;
   - the `i` button per row shows the full label, current value and source, the checks that need it and
     the typical value (reference only, never used);
   - choices with 4 options or fewer are segmented buttons, more are a select (Arabic labels, the English
     value is sent);
   - numbers and ranges are checked in the browser before sending; server errors show on the same row;
   - Enter moves to the next empty field, on the last field it sends; "Send and run checks" sends what is
     filled (partial sending allowed);
   - a complete card (or one replaced by the next data round) collapses to one line, expandable, read-only.
6. Outputs go to `outputs/agent/` as with the CLI. Approved versions (`<sheet>_vN.json`) are not shown in
   the 3D view yet. New CRs on a sheet build on its latest approved or reviewed version, except versions
   built on demo data (the old demo v1/v2 of sheet 7 are skipped as a base).
9. Answers: one per line, separated by `;`, or by a comma before the next id (`F01 = 300, F02 = 40`).
   "Load demo data" (sheet 7 only) fills the open card with illustrative values, never stored.
10. Review mode: see "Drawing confidence and Review mode" in `docs/agent_design.md`.
7. The key is read when the server starts: after setting `ANTHROPIC_API_KEY`, restart `npm run dev`
   (or the server).
8. Screenshots of the card: `outputs/agent/ui/` (English and Arabic, dark and light).

## Enabling Claude (API)

1. Copy `agent/.env.example` to `agent/.env` (git-ignored) and set `ANTHROPIC_API_KEY`, or set the
   environment variable (the environment wins over the file). The key is read only from there and never logged.
2. `ANTHROPIC_MODEL` (default `claude-sonnet-5-5`), `AGENT_MAX_TOKENS`, `AGENT_LANGUAGE` (auto / en / ar).
3. Run the CLI without `--offline`. Without a key it falls back to offline mode with a notice.
4. Live test: `pytest -m api` with the key set.

The LLM only chooses tools and words. It cannot confirm, approve or reject (deterministic parsing of the
engineer's message), never does arithmetic, and `record_engineer_answers` refuses a value whose numbers are
not in the engineer's latest message.

## Enabling speech

In the browser (Castor): hold the mic to talk or tap to start/stop; Esc cancels. The recording goes to
`POST /api/agent/transcribe` (local Whisper, when installed as below); without it the browser's own speech
recognition is used where available. The text is normalised (numbers, units, tags), unknown tags are
highlighted, and nothing is sent until the engineer presses Send. Replies can be read aloud (speaker
button, off by default). Dev test: `?fakeMic=1` with the `takween-agent-fake-stt` launch config.

CLI:

1. `pip install -r agent/requirements-speech.txt` (faster-whisper, sounddevice, numpy).
2. Fetch a model once (nothing is downloaded at run time; `local_files_only=True`), e.g. in Python:
   `from faster_whisper import WhisperModel; WhisperModel("small")` (needs internet once).
   Sizes on CPU int8: `tiny` (~75 MB, fast, weak on Arabic), `base` (~145 MB), `small` (~480 MB, recommended
   for Arabic + English), `medium` (~1.5 GB, better accuracy, slow on a laptop CPU).
3. Set `STT_BACKEND=whisper` and `STT_MODEL=small` (environment or `agent/.env`).
4. `python -m agent.cli --graph ... --offline --voice`: press Enter to speak, Enter again to stop; check the
   transcript, answer the tag questions, then Enter = send, `e` = edit, `c` = cancel.

## Known limits

- Change kinds: resize a pump discharge/suction line or the line through an item, close/open a valve,
  like-for-like replacement. Other changes are refused with the supported list.
- Screening checks only (single-phase liquid, steady state). Out of scope: surge/water hammer, two-phase,
  pipe stress, detailed heat transfer, control loop tuning (loops in the area are listed for review).
- Identified unknown equipment is recorded but gets no type-specific check yet.
- The OPEN100 graphs carry no process data, so every check needs the card first; most sheets end at NEEDS DATA.
- Example requests still name untagged items by type and node id ("Close gate valve (<id>)"), as agreed earlier.
- Check names and reasons in the result table stay English in Arabic replies (headers and verdicts are translated).
- Deep-check thresholds in `triggers.yaml` are marked for review with a process engineer.
- Report text is in English (chat replies follow the engineer's language).
- The offline parser understands the phrasings in the tests; free wording is better with Claude.
- An approved CR whose patch no longer applies to the latest approved version is refused; it must be
  rejected and opened again (no automatic rebase).

## Next milestone

None planned in this build. Candidates: load approved versions into the 3D view; use the viewer selection
as context ("close this valve"); Review card in Arabic; more change kinds
(add/remove a branch, new instrument); per-item checks for identified equipment; a report in Arabic.

## Open questions (safest option taken, please confirm)

1. A FAIL in the main checks blocks approval; a FAIL in the what-if review does not (it becomes a PSSR item).
2. Valves that are open only by assumption are treated as open for the affected area (wider area = safer);
   the reply states how many.
3. The ASME B16.5 Group 1.1 ratings in `agent/data/asme_b16_5_ratings.json` are marked `to_verify` against
   the standard before use in a real review.
4. When a tag is shared by a valve and its instrument bubble (MOV 2111 = valve74 and instrumentation23),
   close/open and like-for-like target the valve; a resize or a check on the instrument uses the instrument.
5. The pumps whose deadhead is checked when a valve closes come from topology (`pumps_feeding`), so on sheet 7
   the FWS pumps are included with the ACW pumps. The engineer can answer "flow after the change" per pump.
6. "Flow after the change" is asked when an outlet remains open (the agent does not compute the redistribution).
7. Spoken "بي" is read as P (Arabic has no separate sound); a tag that then misses exactly is asked about.
8. A CR id that does not exist is never replaced by the active CR ("confirm CR-007" with only CR-001 open
   does nothing).
9. `engineer` was added to the schema source enum without bumping schema_version (as instructed); the viewer
   should accept it as a source label.
