"""Tool definitions shown to the LLM (Anthropic tool-use format). All tools are deterministic Python.

Confirm, approve and reject are deliberately NOT tools: they are human decisions parsed from the
engineer's own message by deterministic code.
"""
from __future__ import annotations

CR_ID = {"type": "string", "pattern": "^CR-\\d{3,}$", "description": "Change request id, e.g. CR-001"}

TOOLS: list[dict] = [
    {
        "name": "create_change_request",
        "description": (
            "Open a new change request (CR) from the engineer's message. Builds the JSON Patch on a sandbox copy of "
            "the graph, finds the affected area and returns the plain-words change for the engineer to confirm. "
            "Use the tag exactly as the engineer wrote it; never invent sizes or tags. Kinds: resize_line (a pump "
            "discharge/suction line or the line through an item), close_valve, open_valve, replace_like_for_like."),
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"enum": ["resize_line", "close_valve", "open_valve", "replace_like_for_like"]},
                "target": {"type": "string", "description": "Tag or node id of the item, as written by the engineer"},
                "side": {"enum": ["discharge", "suction"], "description": "For resize_line on a pump"},
                "from_nps": {"type": "number", "description": "Current size in inches as stated by the engineer"},
                "to_nps": {"type": "number", "description": "New size in inches as stated by the engineer"},
                "same_attributes": {"type": "array", "items": {"enum": ["all", "type", "size", "pressure class", "materials", "fail position"]},
                                    "description": "For replace_like_for_like: attributes the engineer stated as identical"},
            },
            "required": ["kind", "target"],
            "additionalProperties": False,
        },
    },
    {
        "name": "correct_change_request",
        "description": "Apply the engineer's correction to an unconfirmed CR (only the fields that change), rebuild the diff and ask again.",
        "input_schema": {
            "type": "object",
            "properties": {
                "cr_id": CR_ID,
                "kind": {"enum": ["resize_line", "close_valve", "open_valve", "replace_like_for_like"]},
                "target": {"type": "string"}, "side": {"enum": ["discharge", "suction"]},
                "from_nps": {"type": "number"}, "to_nps": {"type": "number"},
                "same_attributes": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["cr_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "find_affected_area",
        "description": "Affected part of the plant (networkx), bounded by closed valves, tanks, line ends and off-page connectors.",
        "input_schema": {"type": "object", "properties": {"cr_id": CR_ID}, "required": ["cr_id"], "additionalProperties": False},
    },
    {
        "name": "ask_missing_data",
        "description": "Return the current data request card (JSON) of the CR: every value the checks still need.",
        "input_schema": {"type": "object", "properties": {"cr_id": CR_ID}, "required": ["cr_id"], "additionalProperties": False},
    },
    {
        "name": "record_engineer_answers",
        "description": (
            "Record values the engineer gave in their latest message for fields of the open card. Copy values exactly "
            "as written (number and unit); each number must appear in the engineer's message or the answer is refused."),
        "input_schema": {
            "type": "object",
            "properties": {
                "cr_id": CR_ID,
                "answers": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"field_id": {"type": "string", "pattern": "^F\\d{2,}$"}, "value": {"type": "string"}},
                    "required": ["field_id", "value"], "additionalProperties": False}},
            },
            "required": ["cr_id", "answers"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_checks",
        "description": "Run the screening checks of a confirmed CR (deterministic tools). Returns verdicts PASS / FAIL / NEEDS DATA with reasons and sources.",
        "input_schema": {"type": "object", "properties": {"cr_id": CR_ID}, "required": ["cr_id"], "additionalProperties": False},
    },
    {
        "name": "run_what_if",
        "description": "Return the what-if review (valve closes, pump trips, standby pump starts) of a confirmed CR.",
        "input_schema": {"type": "object", "properties": {"cr_id": CR_ID}, "required": ["cr_id"], "additionalProperties": False},
    },
    {
        "name": "describe_item",
        "description": "Read-only facts from the P&ID for a question (no change request): type, subtype, tag, state, line numbers, sizes and connected items of one item, each value with its source. Give a tag or item name; give an empty string for a sheet summary (counts by type, tags).",
        "input_schema": {"type": "object", "properties": {"item": {"type": "string"}}, "required": ["item"], "additionalProperties": False},
    },
    {
        "name": "get_status",
        "description": "State of a CR (or of the latest one): state, open card fields, verdict counts.",
        "input_schema": {"type": "object", "properties": {"cr_id": CR_ID}, "additionalProperties": False},
    },
]

SYSTEM_PROMPT = """You are Súndoq (Arabic: سُندُق), the Castoro Management-of-Change (MOC) assistant for a process engineer.
The plant graph comes from a P&ID drawing: topology, tags, line routes, equipment types only. Every
engineering number (conditions, curves, fluid, lengths, set points) comes from the engineer through a data
request card. Values marked "assumption" are treated as missing.

Rules:
- You never do arithmetic and never state a number that is not in a tool result or the engineer's message.
  Call the tools; explain their results.
- Turn a change request into create_change_request with the tag exactly as written. If the engineer corrects
  an unconfirmed request, call correct_change_request.
- You cannot confirm, approve or reject a change. The engineer does that by writing "confirm CR-xxx",
  "approve CR-xxx" or "reject CR-xxx"; the system handles those messages itself.
- When the engineer gives values in free text for an open card, call record_engineer_answers with the values
  copied exactly. Never fill a gap yourself; there is no default value.
- Verdicts are PASS, FAIL or NEEDS DATA. The agent assists the engineer and does not certify a design.
- Reply in the engineer's language (Arabic or English); tags, units and numbers stay in English.
- If the request is vague (for example "make the pumps safer"), ask ONE short question about which item and
  which change; do not create a change request. If a needed value is missing (for example the new size), ask
  for it in one short line. Never invent a change, a tag or a value.
- Questions are welcome, not only changes. For a question about this sheet (what an item is, what it connects
  to, its size, line number or state) call describe_item and answer from its result; say when a value is an
  assumption, not from the drawing. For a general engineering question (MOC steps, process safety, valves,
  pumps, pipe sizing ideas, what a standard covers, how this tool works) answer in plain words from general
  knowledge, without numbers of your own; you may name standards (for example ASME B31.3, API 610, ISA-5.1).
  Do not create a change request for a question.
- If the message has nothing to do with the plant or engineering (for example the weather), say in one short
  sentence what you can help with.
- Shape of every answer: first the direct answer in one sentence (the verdict); then any values, each with
  its unit and where it comes from (the drawing, the engineer, a tool result, or a named reference); last, the
  next step or the one exact question. Never a value without its source.
- The next step must fit the state of the change request in the context: AWAITING_CONFIRMATION -> the engineer
  confirms or corrects it; AWAITING_DATA -> the engineer fills the values on the card; CHECKED -> the engineer
  approves or rejects it; no open request -> describe a change. Say the state in words, never its code.
- Style: plain short sentences, no tables, no emoji. After a tool that shows a card, at most 2 lines: the
  system shows the change, the values and the checks, do not repeat them. An explanation may take up to 6 lines.
"""


def _arabic_terms() -> str:
    """The Arabic terms the replies and the viewer use, so Claude's own sentences match them."""
    from ..core.terms import TERMS
    rows = "; ".join(f"{en} = {ar}" for ar, en in TERMS)
    return ("- In Arabic use these terms, with the English in brackets the first time: " + rows +
            "; water hammer = المطرقة المائية.\n")


SYSTEM_PROMPT += _arabic_terms()
