# Súndoq (Castoro MOC agent) - design

Management-of-Change assistant for a process engineer (Arabic or English). It turns a change
request into a JSON Patch on a sandbox copy of `graph.json`, finds the affected part of the plant,
runs deterministic screening checks, and records the engineer's decision. It assists the engineer;
it does not certify a design.

## Architecture

```
agent/
  settings.py          env first, then agent/.env (python-dotenv); model only from ANTHROPIC_MODEL
  core/                pure Python, no LLM
    graph_model.py     load graph, tag index (tags match with/without space or hyphen), prop provenance
    jsonpatch.py       RFC 6902 apply (add/remove/replace/test/move/copy) + JSON pointers
    sandbox.py         per-CR sandbox copy, schema validation, approved versions <sheet>_vN.json
    lines.py           line tracing (port -> inline valves/fittings/2-way tees -> branch or equipment)
    affected.py        networkx affected-area search
    intent.py          ChangeIntent (structured change) + diff builder + plain-words description
    parser.py          offline rule-based parser (EN/AR): requests, corrections, confirm, answers, approve/reject
    requirements.py    field catalogue: what each check needs, units, ranges, hints
    card.py            data request card (JSON, schema in agent/schemas/) + answer validation
    checks.py          check selection per change kind and item type (quick / deep); calls agent/tools
    triggers.py        deterministic deep-check triggers; thresholds in agent/data/triggers.yaml
    plantdata.py       plant data store outputs/agent/plant_data/<plant>.json (values kept across CRs)
    resolver.py        where each value comes from: sandbox, plant store, reference table, demo
    confidence.py      drawing-reading confidence gate (items of the affected area to review first)
    review.py          Review mode fixes (correct / fix / undo), log and new graph version
    render.py          short EN/AR replies, details block, card and stored-value rows
    whatif.py          what-if review (valve closes, pump trips, standby starts)
    logbook.py         outputs/agent/logs/CR-xxx.jsonl
    report.py          outputs/agent/reports/CR-xxx.md, PSSR checklist, number verifier
    orchestrator.py    CR state machine + chat turn handling (offline or via LLMClient)
  tools/               physics, SI internally, formulas cited, NEEDS DATA instead of guessing
  llm/                 LLMClient interface, AnthropicClient (SDK tool use), ScriptedClient (tests)
  speech/              SpeechInput: NoSpeech, WhisperLocal (optional), FakeTranscriber; normalise.py
  cli.py               terminal chat loop (--offline, --voice)
  server.py            local HTTP bridge for the viewer's Súndoq panel (127.0.0.1 only)
  data/triggers.yaml   deep-check thresholds and confidence thresholds
  tests/fixtures/      fixture_confidence_open100_7.json (made-up confidence, test only, never listed)
```

## CR state machine

```
NEW -> AWAITING_CONFIRMATION --confirm--> CONFIRMED -> (checks) -> AWAITING_DATA --card complete--> CHECKED
          ^   |correction (rebuild diff)                    \------------- no missing data -------> CHECKED
          +---+                                       AWAITING_DATA --new needs--> AWAITING_DATA (new card)
CHECKED --approve (no NEEDS DATA, no FAIL)--> APPROVED (version written)     any open state --reject--> REJECTED
```

`confirm` is held while the affected area has drawing items below the review threshold that the engineer
has not confirmed or fixed (see "Drawing confidence"). The first card of a CR is the quick card; a deep card
follows only if a trigger fires. NOT RUN results never block `approve`.

Confirm, approve and reject are human decisions: they are parsed from the engineer's own message
by deterministic code, in both offline and LLM mode. The LLM cannot trigger them.

## Diff format

RFC 6902 JSON Patch on graph.json, applied only to the sandbox. Each value change is preceded by a
`test` op on the current value so a patch never applies to a graph that has drifted. Example:

```json
[{"op": "test",    "path": "/edges/41/props/nps", "value": {"value": 6, "source": "assumption", "unit": "in"}},
 {"op": "replace", "path": "/edges/41/props/nps", "value": {"value": 4, "unit": "in", "source": "engineer",
                                                            "method": "CR-001 change request"}}]
```

Engineer answers are written the same way (`add` on `/nodes/i/props/<field>` or `/edges/j/props/<field>`,
`{value, unit, source: "engineer"}`). `engineer` is added to the schema source enum (schema_version stays 1.0).

## Tool list (LLM-facing, all deterministic)

| tool | does |
|---|---|
| `create_change_request` | structured intent -> CR id, classification, diff, plain-words summary, affected area |
| `correct_change_request` | merge a correction, rebuild diff, ask for confirmation again |
| `find_affected_area` | networkx search bounded by closed valves, tanks, boundaries, off-page connectors, unknown equipment |
| `ask_missing_data` | data request card JSON for the fields the selected checks still need |
| `record_engineer_answers` | validate answers (type, unit, range), write to sandbox; values must appear in the engineer's message |
| `run_checks` / `run_what_if` | screening checks -> PASS / FAIL / NEEDS DATA with reason and sources |
| `get_status` | CR state, open fields, verdicts |

Physics (agent/tools): pipe velocity, Reynolds, Swamee-Jain, Darcy-Weisbach, ASME B16.5 flange rating,
material screening, pump curve / system curve operating point, NPSH, minimum flow / deadhead,
control valve Cv, check valve presence, fail position, tank time to overflow / run dry, vent capacity,
air cooler duty and outlet temperature, instrument range and set points, orifice beta ratio and dP,
relief capacity, thermal relief. Out of scope: surge, two-phase, pipe stress, detailed heat transfer.

## Missing-data flow

1. Each selected check declares the fields it needs (item, field, unit, type, range, why).
2. A field is usable only if its source is not `assumption`/`unknown` and its value is not null.
   OPEN100 sizes (6 in, assumption), pixel polylines and unknown subtypes are therefore missing.
3. The missing fields of the current stage go into one card (JSON, `agent/schemas/data_request_card.schema.json`,
   `stage` quick or deep; field ids restart at F01 on each card).
   Hints from assumptions.yaml or a cited standard are labelled "typical, for reference" and never used.
4. Answers are validated; invalid ones come back on the card with the reason. Valid ones are written to the
   sandbox with `source: "engineer"`, logged, never asked again.
5. When the card is complete: re-run affected area + checks. New needs -> new card. A check with a missing
   field shows NEEDS DATA and the CR cannot be approved.

## Quick and deep checks

Every change gets a quick check that needs at most three fields; deep checks run only when a deterministic
trigger fires (`agent/core/triggers.py`, thresholds in `agent/data/triggers.yaml`). The LLM never decides a
trigger.

| change | quick check (fields asked) | deep checks and their triggers |
|---|---|---|
| resize line | line velocity and pressure drop, old vs new size (flow, length, fluid; sizes and roughness from ASME B36.10M / Moody, velocity limit from API RP 14E unless a company limit is stored) | pump operating point: line loss increase > 20 % or velocity above the limit. NPSH: suction-side change, or new pump flow above design. Instrument range and set points, control valve Cv, orifice: operating flow (or pump head) changes > 10 %. Tank level: the tank's flow path goes through the changed item. Unknown equipment on the line: identification asked |
| close valve | graph path search: which pumps lose every discharge path (closed valves and check-valve direction respected); asks "can the section be blocked in liquid-full?" and, only for those pumps, "minimum-flow protection?" | deadhead: a pump loses every path and has no minimum-flow protection. Flange rating: a closed valve can see pump shut-off pressure. Thermal relief: engineer says blocked-in liquid-full. Fail position: fail-safe actuator or unknown type. Tank level as above. Check valves on parallel pumps |
| open valve | line velocity on the opened path (expected flow, length, fluid) | fail position, tank level, check valves on parallel pumps |
| like-for-like | engineer confirmation: same type, size, class, materials, fail position | none |

Verdicts: PASS, FAIL, NEEDS DATA, NOT RUN. NOT RUN always carries the reason (the trigger that did not
fire, or the upstream check that could not run), never counts as PASS and does not block approval. The
report lists it under "Checks not run". FAIL and NEEDS DATA block approval.

## Plant data store

`outputs/agent/plant_data/<plant>.json` (plant = sheet id; the fixture uses `fixture_confidence_open100_7`):

```json
{"plant": "open100_7",
 "plant_level": {"fluid": {"value": "water 20 degC", "unit": "-", "source": "engineer", "by": "engineer",
                           "at": "2026-12-07T10:56:07+00:00", "cr": "CR-013"}},
 "items": {"line:<edge1>..<edgeN>": {"label": "discharge line of ACW-PU-211A",
                                     "values": {"flow_rate": {"value": 300.0, "unit": "m3/h", "...": "..."}}},
           "node:<id>": {"label": "ACW-PU-211A", "values": {}}}}
```

Every engineer answer is stored with who, when and the CR, and survives a rejected CR. The next CR shows the
stored and reference values it will use as S1, S2, ... ("Values that will be used"); `S1 = value` changes one
(source engineer, logged). Plant-level keys: fluid, pipe material, atmospheric pressure, velocity limit,
pressure drop limit, material group. The preview is logged (`values_preview` event) so the report verifier
can match its numbers even when the CR is rejected before confirmation.

## Demo data (sheet 7 only)

`load demo data` (Arabic: حمّل بيانات العرض) fills the open card from `agent/examples/demo_values.yaml`.
Demo values are labelled "demo, illustrative" in the card, the results, the answers table (source column)
and the report, whose header says demo data was used. They are never written to the plant store, and a
demo-based version is never used as a base for a later CR.

## Off-page connectors and replies

The affected-area search stops at off-page connectors; they are listed as "continues on sheet X, not
analysed" in the reply and the report. Replies are short: the change, the area size, items to review, values
used, next step. The long part (item list, bounds, control loops) is in `details` (collapsed in the panel).
After a correction the reply shows the diff in words ("now 3 in instead of 4 in"). Internal graph ids never
reach the engineer (test `test_no_internal_ids_in_replies`). Answers may be one per line, separated by `;`,
or by a comma before the next field id (`F01 = 300, F02 = 40`).

## Claude mode, metering, voice

- Claude (`AnthropicClient`, official SDK) routes the engineer's message to the deterministic tools. The
  visible reply is the tool's own text whenever a tool produced one. Claude's own text is shown only when it
  is at most 5 lines and every number in it appears in a source: the engineer's messages, tool results of
  this and earlier turns, or the drawing's tags (`agent/core/guard.py`); otherwise the offline reply is shown.
- A resize without the new size always shows the size card (ASME B36.10M NPS list), also when Claude only
  asked in words; nothing is assumed.
- API failure (no network, timeout, rate limit, bad key, server error): one line ("Claude is not reachable
  (no network); answered offline.") then the offline answer; the conversation is rolled back to stay valid.
- Prompt caching on the system prompt and on the last message; history trimmed to 40 messages, always
  starting at an engineer message.
- Metering (`agent/core/metering.py`): one JSONL row per engineer message in
  `outputs/agent/logs/metering.jsonl` (sheet, CR, model, language, API calls, input / output / cache tokens,
  time to first reply, total time, tools, which reply was shown, error kind) and one log line. No message
  text, key or request headers; httpx / anthropic loggers stay at WARNING.
- Voice in the browser: `POST /api/agent/transcribe` (raw audio body, local Whisper or a fake transcriber in
  tests, 503 when none) and `POST /api/agent/normalize` (browser speech recognition text); both return the
  normalised text and unknown tags. The text goes to the input box, never sent by itself.

## Drawing confidence and Review mode

No confidence value is invented. Today's sheet graphs carry no confidence (dataset reference labels), so
nothing is outlined or listed for them. The vision/OCR stage is expected to give, per value, `confidence`
(0-1), `source: "model"` and optional `alternatives` (array, added to `simulation/schema/graph.schema.json`).

- Thresholds (`triggers.yaml`, `confidence:`): below 0.8 = review, below 0.5 = needs review. A value with
  `source: "engineer"` is never listed or outlined.
- Viewer (calm design, palette cream #FEF0B6, blue #BBD3E0, brown #472F26, IBM Plex Sans / Arabic / Mono):
  one thin blue outline on every part still to confirm ("Confidence" toggle, key C, shows or hides them);
  no red/amber, dots, badges, glow or percentages. Neutral bar "N parts to confirm" with a Review button.
  The scores stay in the data, the review log and Sheet info ("Reading confidence").
- Review mode: one compact card on the right (Properties and the P&ID minimap close while it is open and
  come back after; the rest of the 3D view is dimmed a little; the card's part has a solid brown outline).
  One part at a time, lowest confidence first, "3 of 11" with previous / next and a small "All" list.
  The card shows a large P&ID crop with a thin frame, then the fields: "Read as" (the model's alternatives
  first, a divider, then every type of the category), the tag as a prefilled text field, the connection as a
  list of possible ends, the line size. Changing "Read as" swaps the part in 3D (old part fades and shrinks,
  new one grows in, about 350 ms, no bounce, instant with reduced motion; the camera stays) without saving.
  Confirm (Enter) saves what the fields show (unchanged = confirmed, changed = fixed), then "Saved. Undo"
  for 4 s and the next part; Skip (N); Esc closes. Súndoq's "Review now" opens the same card with only that
  change's parts ("3 parts in this change to confirm"); the change's checks wait until they are confirmed.
- `POST /api/agent/review` applies the actions (`agent/core/review.py`), validates the graph against the
  schema, writes `outputs/agent/graphs/<sheet>_vN.json` (meta `"review": true`) and appends one row per action
  to `outputs/agent/review/<sheet>.jsonl` (seq, ts, who, kind, id, field, action, old, new, version). The
  original graph is never changed. Undo restores the last value that was not undone.
- Súndoq works on the latest reviewed graph (`GET /api/agent/graph`). Its confirmation lists low-confidence
  items of the affected area first with a "Review now" button; `confirm` waits until each is confirmed or
  fixed (`confidence_gate` event).
- Test fixture: `agent/tests/fixtures/fixture_confidence_open100_7.json` (built by
  `make_confidence_fixture.py` from sheet 7; method "test fixture: made-up confidence, not a model output").
  Served only for its exact id, opened in the viewer with `?fixture=confidence` in dev, shown as "Test
  fixture", never in `public/graphs/index.json`.

## Data request card - JSON Schema

Copy of `agent/schemas/data_request_card.schema.json` (the file is the source; a test checks they match).

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://takween.local/schema/data_request_card.schema.json",
  "title": "TAKWEEN MOC agent - data request card",
  "description": "One card per change-request round. Lists every value the selected checks need whose source is missing, 'assumption' or 'unknown'. The web UI renders it as a card in the chat; the CLI renders it as a numbered form. Hints are labelled 'typical, for reference' and are never used in a calculation.",
  "type": "object",
  "required": [
    "card_id",
    "cr_id",
    "language",
    "created",
    "status",
    "fields"
  ],
  "additionalProperties": false,
  "properties": {
    "card_id": {
      "type": "string",
      "pattern": "^CR-\\d{3,}-card-\\d+$"
    },
    "cr_id": {
      "type": "string",
      "pattern": "^CR-\\d{3,}$"
    },
    "language": {
      "enum": [
        "en",
        "ar"
      ]
    },
    "created": {
      "type": "string"
    },
    "status": {
      "enum": [
        "open",
        "complete"
      ]
    },
    "fields": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "required": [
          "field_id",
          "item_tag",
          "item_ref",
          "field",
          "label",
          "unit",
          "current",
          "why",
          "input_type",
          "range",
          "choices",
          "format",
          "hint",
          "datasheet_upload",
          "answer",
          "error"
        ],
        "additionalProperties": false,
        "properties": {
          "field_id": {
            "type": "string",
            "pattern": "^F\\d{2,}$"
          },
          "item_tag": {
            "type": "string",
            "description": "Tag or readable label of the item (e.g. ACW-PU-211A)."
          },
          "item_ref": {
            "oneOf": [
              {
                "type": "object",
                "required": [
                  "kind",
                  "id"
                ],
                "additionalProperties": false,
                "properties": {
                  "kind": {
                    "const": "node"
                  },
                  "id": {
                    "type": "string"
                  }
                }
              },
              {
                "type": "object",
                "required": [
                  "kind",
                  "edges"
                ],
                "additionalProperties": false,
                "properties": {
                  "kind": {
                    "const": "line"
                  },
                  "edges": {
                    "type": "array",
                    "items": {
                      "type": "string"
                    },
                    "minItems": 1
                  }
                }
              }
            ]
          },
          "field": {
            "type": "string"
          },
          "label": {
            "type": "string"
          },
          "unit": {
            "type": "string"
          },
          "current": {
            "type": "object",
            "required": [
              "value",
              "unit",
              "source"
            ],
            "additionalProperties": false,
            "properties": {
              "value": {},
              "unit": {
                "type": [
                  "string",
                  "null"
                ]
              },
              "source": {
                "type": "string"
              }
            }
          },
          "why": {
            "type": "array",
            "items": {
              "type": "string"
            },
            "minItems": 1,
            "description": "Checks that need this value."
          },
          "input_type": {
            "enum": [
              "number",
              "choice",
              "text"
            ]
          },
          "range": {
            "oneOf": [
              {
                "type": "null"
              },
              {
                "type": "object",
                "required": [
                  "min",
                  "max"
                ],
                "additionalProperties": false,
                "properties": {
                  "min": {
                    "type": [
                      "number",
                      "null"
                    ]
                  },
                  "max": {
                    "type": [
                      "number",
                      "null"
                    ]
                  }
                }
              }
            ]
          },
          "choices": {
            "oneOf": [
              {
                "type": "null"
              },
              {
                "type": "array",
                "items": {
                  "type": "string"
                },
                "minItems": 1
              }
            ]
          },
          "format": {
            "type": [
              "string",
              "null"
            ]
          },
          "hint": {
            "oneOf": [
              {
                "type": "null"
              },
              {
                "type": "object",
                "required": [
                  "text",
                  "label",
                  "source"
                ],
                "additionalProperties": false,
                "properties": {
                  "text": {
                    "type": "string"
                  },
                  "label": {
                    "const": "typical, for reference"
                  },
                  "source": {
                    "type": "string"
                  }
                }
              }
            ]
          },
          "datasheet_upload": {
            "type": "boolean"
          },
          "answer": {
            "oneOf": [
              {
                "type": "null"
              },
              {
                "type": "object",
                "required": [
                  "value",
                  "unit",
                  "raw",
                  "at"
                ],
                "additionalProperties": false,
                "properties": {
                  "value": {},
                  "unit": {
                    "type": "string"
                  },
                  "raw": {
                    "type": "string"
                  },
                  "at": {
                    "type": "string"
                  },
                  "source": {
                    "enum": [
                      "engineer",
                      "demo (illustrative)",
                      "unknown (engineer)"
                    ],
                    "description": "demo (illustrative) = filled by 'Load demo data'; never stored as plant data. unknown (engineer) = the engineer does not know the value: value is null, never stored or used, the check stays NEEDS DATA"
                  }
                }
              }
            ]
          },
          "error": {
            "type": [
              "string",
              "null"
            ]
          }
        }
      }
    },
    "stage": {
      "enum": [
        "quick",
        "deep"
      ],
      "description": "quick = minimum data of the quick check; deep = data of the deep checks whose trigger fired"
    }
  }
}
```

## Logs and report

`outputs/agent/logs/CR-xxx.jsonl` (one event per line: message, classification, diff, confirmation,
tool call with inputs/outputs, card, answer, verdict, decision, values_preview, plant_data, confidence_gate,
drawing_review; who, when). The report has sections for the checks that ran, "Checks not run" with reasons,
"Stored and reference values used", the sources of every number, and the engineer's answers with their
source (engineer or demo, illustrative).
`outputs/agent/reports/CR-xxx.md` is written only after the verifier has matched every number in it to
a value in that CR's log (tool calls, engineer answers, engineer messages).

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

In the browser (Súndoq): hold the mic to talk or tap to start/stop; Esc cancels. The recording goes to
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

