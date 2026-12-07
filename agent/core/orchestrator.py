"""Orchestrator: CR state machine, chat turns (offline parser or LLM tool use), logs, reports, versions.

States: AWAITING_CONFIRMATION -> (confirm) -> AWAITING_DATA <-> (answers) -> CHECKED -> APPROVED
        any open state -> REJECTED
Confirm / approve / reject are parsed deterministically from the engineer's message in every mode.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import jsonschema
import yaml

from ..llm.base import LLMClient
from ..llm.tools_schema import SYSTEM_PROMPT, TOOLS
from . import affected as aff
from . import render
from .card import answer_ops, build_card, now, open_fields, validate_answer, validate_card
from .checks import NOT_RUN, Ctx, Values, evaluate, plan_quick, _Ids, source_text
from .confidence import low_confidence
from .graph_model import GraphIndex, load_graph, usable
from .plantdata import PLANT_LEVEL, PlantData
from .requirements import FIELDS
from .resolver import Resolver
from . import triggers as trg
from .intent import ChangeIntent, Plan, build_plan
from .logbook import Logbook, next_cr_number, utc_now
from .parser import Parsed, detect_lang, parse
from .report import build_report, pssr, verify_report
from .jsonpatch import PatchError
from .sandbox import Sandbox, next_version_path, sheet_name, write_version

log = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parents[2]
OPEN_STATES = {"AWAITING_CONFIRMATION", "AWAITING_DATA", "CHECKED"}
DEMO_FILE = REPO / "agent" / "examples" / "demo_values.yaml"
DEMO_METHOD = "demo data (illustrative)"


def is_demo_version(meta_path: Path) -> bool:
    """Approved versions built on demo (illustrative) values are never used as a base."""
    if not meta_path.exists():
        return False
    m = json.loads(meta_path.read_text(encoding="utf-8"))
    return bool(m.get("demo")) or "illustrative" in str(m.get("approved_by", ""))


@dataclass
class CR:
    id: str
    intent: ChangeIntent
    plan: Plan
    sandbox: Sandbox
    log: Logbook
    lang: str
    created: str
    state: str = "AWAITING_CONFIRMATION"
    area: dict = field(default_factory=dict)
    results: list[dict] = field(default_factory=list)
    whatif: list[dict] = field(default_factory=list)
    cards: list[dict] = field(default_factory=list)
    answers: list[dict] = field(default_factory=list)
    base_src: str = ""                          # graph the CR was opened on (original or latest approved version)
    base_index: Optional[GraphIndex] = None
    plant_answers: dict[str, dict] = field(default_factory=dict)   # plant-level answers of this CR (incl. demo)
    demo_used: bool = False
    stored_list: list[dict] = field(default_factory=list)          # S1.. values listed at confirmation
    not_run: list[dict] = field(default_factory=list)
    stage: str = ""
    graph_search: str = ""

    @property
    def card(self) -> Optional[dict]:
        return self.cards[-1] if self.cards and self.cards[-1]["status"] == "open" else None


@dataclass
class Reply:
    text: str
    cr_id: Optional[str] = None
    state: Optional[str] = None
    card: Optional[dict] = None
    data: dict = field(default_factory=dict)
    details: str = ""                           # long part (item list, bounds, loops): collapsed in the panel


class Orchestrator:
    def __init__(self, graph_path: Path | str, out_dir: Path | str | None = None, llm: Optional[LLMClient] = None,
                 language: str = "auto", engineer: str = "engineer"):
        self.graph_path = Path(graph_path)
        self.base = load_graph(self.graph_path)
        self.base_gi = GraphIndex(self.base)
        self.out = Path(out_dir) if out_dir else REPO / "outputs" / "agent"
        self.logs_dir, self.reports_dir = self.out / "logs", self.out / "reports"
        self.graphs_dir, self.sandbox_dir = self.out / "graphs", self.out / "sandbox"
        self.llm = llm
        self.language = language
        self.engineer = engineer
        self.crs: dict[str, CR] = {}
        self.active: Optional[str] = None
        self.llm_messages: list[dict] = []
        self.pending_suggestion: Optional[ChangeIntent] = None
        self._last_engineer_text = ""
        self._rendered: list[str] = []
        self._lang = "en"
        self.plant = PlantData.for_sheet(self.out, self.base_gi.sheet_id)
        demo = yaml.safe_load(DEMO_FILE.read_text(encoding="utf-8")) if DEMO_FILE.exists() else {}
        self.demo: Optional[dict] = demo if demo and demo.get("sheet") == self.base_gi.sheet_id else None

    # ================================================================ chat entry point
    def handle(self, text: str, who: Optional[str] = None) -> Reply:
        who = who or self.engineer
        self._last_engineer_text = text
        self._lang = self.language if self.language in ("en", "ar") else detect_lang(text)
        p = parse(text, self.base_gi)
        cr = self._cr(p.cr)
        if cr and p.kind != "change":
            cr.log.event("message", who, text=text)
            cr.lang = self._lang
        if p.kind == "confirm":
            return self.confirm(cr, who, text)
        if p.kind == "approve":
            return self.approve(cr, who)
        if p.kind == "reject":
            return self.reject(cr, who)
        if p.kind == "answers":
            return self._reply_record(cr, [{"field_id": k, "value": v} for k, v in p.answers.items()], who, check_text=False)
        if p.kind == "stored":
            return self.set_stored(cr, p.answers, who)
        if p.kind == "demo":
            return self.load_demo(cr)
        if p.kind == "status":
            return Reply(self._status_text(cr), cr.id if cr else None, cr.state if cr else None)
        if p.kind == "card":
            if cr and cr.card:
                return Reply(render.card_form(cr.card, self._lang), cr.id, cr.state, cr.card)
            return Reply(render.t(self._lang, "no_cr"))
        if p.kind == "yes" and self.pending_suggestion is not None:
            it, self.pending_suggestion = self.pending_suggestion, None
            return self._reply_create(it, who, text)
        if self.llm is not None:
            return self._llm_turn(text, who)
        if p.kind == "change" and p.intent:
            return self._reply_create(p.intent, who, text)
        if p.kind == "correction" and cr and p.intent:
            return self._reply_correct(cr, p.intent, who, text)
        return Reply(render.t(self._lang, "not_understood" if self.crs else "no_cr"), cr.id if cr else None,
                     cr.state if cr else None)

    def handle_speech(self, raw: str, normalized: str, confirmed: str, who: Optional[str] = None,
                      backend: str = "") -> Reply:
        """A voice message the engineer confirmed (or edited). Raw transcript and confirmed text are logged
        as separate events, in the CR the message concerns (else in logs/session.jsonl)."""
        who = who or self.engineer
        r = self.handle(confirmed, who)
        cr = self.crs.get(r.cr_id) if r.cr_id else None
        lb = cr.log if cr else Logbook(self.logs_dir / "session.jsonl", "session")
        lb.event("speech_raw", who, raw=raw, normalized=normalized, backend=backend)
        lb.event("speech_confirmed", who, text=confirmed, edited=confirmed != normalized)
        return r

    def _cr(self, cr_id: Optional[str]) -> Optional[CR]:
        if cr_id:
            return self.crs.get(cr_id)           # a named but unknown CR is never replaced by another one
        return self.crs.get(self.active) if self.active else None

    # ================================================================ tools (offline + LLM)
    def tool_create_change_request(self, kind: str, target: str, side: Optional[str] = None,
                                   from_nps: Optional[float] = None, to_nps: Optional[float] = None,
                                   same_attributes: Optional[list[str]] = None, text: str = "",
                                   who: Optional[str] = None) -> dict:
        intent = ChangeIntent(kind, target, side, from_nps, to_nps, same_attributes or [], text)
        num = max(next_cr_number(self.logs_dir), max((int(k[3:]) for k in self.crs), default=0) + 1)
        cr_id = f"CR-{num:03d}"
        base, base_src = self._latest_base()
        base_gi = GraphIndex(base)
        plan = build_plan(base_gi, intent, cr_id)
        if not plan.ok:
            prob = plan.problem or {}
            if prob.get("key") == "tag_suggest":
                first = prob["suggestions"][0].split(" (")[0]
                self.pending_suggestion = ChangeIntent(kind, first, side, from_nps, to_nps, same_attributes or [], text)
            return {"ok": False, "problem": prob, "message": self._problem_text(prob)}
        sb = Sandbox(base, self.graph_path)
        lb = Logbook(self.logs_dir / f"{cr_id}.jsonl", cr_id)
        cr = CR(cr_id, intent, plan, sb, lb, self._lang, utc_now(), base_src=base_src, base_index=base_gi)
        self.crs[cr_id] = cr
        self.active = cr_id
        lb.event("message", who or self.engineer, text=text or self._last_engineer_text)
        lb.event("classification", "agent", classification=plan.classification, intent=intent.to_dict(),
                 base_graph=base_src)
        self._apply_plan(cr)
        return self._confirmation_payload(cr)

    def tool_correct_change_request(self, cr_id: str, who: Optional[str] = None, **fields: Any) -> dict:
        cr = self.crs.get(cr_id)
        if cr is None or cr.state != "AWAITING_CONFIRMATION":
            return {"ok": False, "message": render.t(self._lang, "approve_blocked_state", cr=cr_id,
                                                     state=cr.state if cr else "unknown")}
        corr = ChangeIntent(fields.get("kind") or "", fields.get("target") or "", fields.get("side"),
                            fields.get("from_nps"), fields.get("to_nps"), fields.get("same_attributes") or [], "")
        new = cr.intent.merged(corr)
        plan = build_plan(cr.base_index or self.base_gi, new, cr.id)
        if not plan.ok:
            return {"ok": False, "problem": plan.problem, "message": self._problem_text(plan.problem or {})}
        cr.log.event("correction", who or self.engineer, before=cr.intent.to_dict(), after=new.to_dict())
        old_words = cr.plan.words
        cr.intent, cr.plan = new, plan
        cr.log.event("classification", "agent", classification=plan.classification, intent=new.to_dict())
        self._apply_plan(cr)
        out = self._confirmation_payload(cr)
        changed = render.word_diff(old_words, plan.words, cr.lang)
        out["message"] = render.t(cr.lang, "corrected_short", cr=cr.id, what=changed) + "\n" + \
            render.t(cr.lang, "confirm_next_short", cr=cr.id)
        return out

    def tool_find_affected_area(self, cr_id: str) -> dict:
        cr = self.crs[cr_id]
        cr.area = self._area(cr)
        return {k: v for k, v in cr.area.items() if k not in ("nodes", "edges")}

    def tool_ask_missing_data(self, cr_id: str) -> dict:
        cr = self.crs[cr_id]
        return cr.card or {"status": "no open card", "state": cr.state}

    def tool_record_engineer_answers(self, cr_id: str, answers: list[dict], who: Optional[str] = None,
                                     check_text: bool = True, demo: bool = False) -> dict:
        cr = self.crs.get(cr_id)
        if cr is None or cr.card is None:
            return {"ok": False, "message": "no open data request card"}
        card = cr.card
        by_id = {f["field_id"]: f for f in card["fields"]}
        accepted, refused = 0, 0
        msg_nums = set(re.findall(r"\d+(?:\.\d+)?", self._last_engineer_text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))))
        for a in answers:
            fld = by_id.get(a["field_id"])
            raw = str(a["value"])
            if fld is None:
                refused += 1
                continue
            if check_text and any(n not in msg_nums for n in re.findall(r"\d+(?:\.\d+)?", raw)):
                fld["error"] = "value not found in the engineer's message"
                cr.log.event("answer_rejected", "agent", field_id=fld["field_id"], raw=raw, reason=fld["error"])
                refused += 1
                continue
            val, err = validate_answer(fld, raw)
            if err:
                fld["error"] = err
                cr.log.event("answer_rejected", who or self.engineer, card_id=card["card_id"], field_id=fld["field_id"],
                             item_tag=fld["item_tag"], field=fld["field"], raw=raw, reason=err)
                refused += 1
                continue
            method = f"{cr.id} {card['card_id']} {fld['field_id']}" + (f", {DEMO_METHOD}" if demo else "")
            cr.sandbox.apply(answer_ops(cr.sandbox.index, fld, val, method))
            fld["answer"] = {"value": val, "unit": fld["unit"], "raw": raw, "at": now(),
                             "source": "demo (illustrative)" if demo else "engineer"}
            fld["error"] = None
            by = who or self.engineer
            ev = cr.log.event("answer", by, card_id=card["card_id"], field_id=fld["field_id"],
                              item_tag=fld["item_tag"], field=fld["field"], value=val, unit=fld["unit"], raw=raw,
                              **({"demo": True, "method": DEMO_METHOD} if demo else {}))
            cr.answers.append({**{k: ev[k] for k in ("item_tag", "field", "value", "unit", "card_id")}, "ts": ev["ts"],
                               "demo": demo})
            ref = ("node", fld["item_ref"]["id"]) if fld["item_ref"]["kind"] == "node" else \
                ("line", tuple(fld["item_ref"]["edges"]))
            if fld["field"] in PLANT_LEVEL:
                prop = {"value": val, "source": "engineer", "method": method}
                if fld["unit"] not in ("-", ""):
                    prop["unit"] = fld["unit"]
                cr.plant_answers[fld["field"]] = prop
            if demo:
                cr.demo_used = True
            elif not FIELDS[fld["field"]].writes_subtype:
                self.plant.put(fld["field"], ref, fld["item_tag"], val, fld["unit"], by, cr.id)
                cr.log.event("plant_data", "agent", action="stored", field=fld["field"], item=fld["item_tag"],
                             path=self._rel(self.plant.path))
            accepted += 1
        validate_card(card)
        self._save_sandbox(cr)
        out: dict[str, Any] = {"ok": True, "accepted": accepted, "refused": refused, "open": len(open_fields(card))}
        if not open_fields(card):
            card["status"] = "complete"
            cr.log.event("card", "agent", card_id=card["card_id"], status="complete")
            out["pipeline"] = self._run_pipeline(cr)
        return out

    def tool_run_checks(self, cr_id: str) -> dict:
        cr = self.crs[cr_id]
        if cr.state == "AWAITING_CONFIRMATION":
            return {"ok": False, "message": "the change is not confirmed by the engineer yet"}
        return {"state": cr.state, "results": cr.results}

    def tool_run_what_if(self, cr_id: str) -> dict:
        cr = self.crs[cr_id]
        if cr.state == "AWAITING_CONFIRMATION":
            return {"ok": False, "message": "the change is not confirmed by the engineer yet"}
        return {"state": cr.state, "what_if": cr.whatif}

    def tool_get_status(self, cr_id: Optional[str] = None) -> dict:
        cr = self._cr(cr_id)
        if cr is None:
            return {"state": "no change request"}
        counts: dict[str, int] = {}
        for r in cr.results + cr.whatif:
            counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
        return {"cr_id": cr.id, "state": cr.state, "classification": cr.plan.classification,
                "open_fields": len(open_fields(cr.card)) if cr.card else 0, "verdicts": counts}

    # ================================================================ decisions
    def confirm(self, cr: Optional[CR], who: str, text: str) -> Reply:
        if cr is None:
            return Reply(render.t(self._lang, "no_cr"))
        if cr.state != "AWAITING_CONFIRMATION":
            return Reply(render.t(cr.lang, "approve_blocked_state", cr=cr.id, state=cr.state), cr.id, cr.state)
        low = self.low_confidence(cr)
        if low:
            cr.log.event("confidence_gate", "agent", items=low)
            msg = render.t(cr.lang, "conf_gate", cr=cr.id, n=len(low)) + "\n" + \
                "\n".join(f"- {render.conf_row(r)}" for r in low)
            return Reply(msg, cr.id, cr.state, data={"low_confidence": low})
        cr.log.event("confirmation", who, text=text, diff_ops=len(cr.sandbox.ops), words=cr.plan.words,
                     values_used=cr.stored_list)
        res = self._run_pipeline(cr)
        head = render.t(cr.lang, "confirmed", cr=cr.id, who=who)
        return Reply(head + "\n\n" + res["message"], cr.id, cr.state, cr.card, res, details=res.get("details", ""))

    def approve(self, cr: Optional[CR], who: str) -> Reply:
        if cr is None:
            return Reply(render.t(self._lang, "no_cr"))
        lang = cr.lang
        if cr.state != "CHECKED":
            return Reply(render.t(lang, "approve_blocked_state", cr=cr.id, state=cr.state), cr.id, cr.state, cr.card)
        needs = [r for r in cr.results + cr.whatif if r["verdict"] == "NEEDS DATA"]
        if needs:
            return Reply(render.t(lang, "approve_blocked_needs", cr=cr.id, n=len(needs)), cr.id, cr.state)
        fails = [r for r in cr.results if r["verdict"] == "FAIL"]
        if fails:
            return Reply(render.t(lang, "next_blocked_fail", cr=cr.id, n=len(fails)), cr.id, cr.state)
        latest, latest_src = self._latest_base()
        final = Sandbox(latest, self.graph_path)
        try:
            final.apply(cr.sandbox.ops)              # the CR patch on the latest approved graph; test ops catch conflicts
        except (PatchError, ValueError) as exc:
            cr.log.event("error", "agent", error="patch does not apply to the latest approved graph",
                         base_graph=latest_src, detail=str(exc)[:300])
            return Reply(render.t(lang, "approve_conflict", cr=cr.id, base=latest_src), cr.id, cr.state)
        vpath = next_version_path(self.graphs_dir, sheet_name(self.graph_path))
        decision = {"decision": "approved", "who": who, "ts": utc_now()}
        ok, rpath, bad = self._write_report(cr, decision, vpath)
        if not ok:
            return Reply(render.t(lang, "report_rejected", cr=cr.id, bad=", ".join(bad[:5])), cr.id, cr.state)
        written = write_version(final, self.graphs_dir, {"cr": cr.id, "approved_by": who, "ts": decision["ts"],
                                                         "applied_on": latest_src, "demo": cr.demo_used})
        cr.log.event("decision", who, decision="approved", version=self._rel(written), applied_on=latest_src)
        cr.state = "APPROVED"
        self.active = None
        return Reply(render.t(lang, "approved", cr=cr.id, who=who, path=self._rel(written), report=self._rel(rpath)),
                     cr.id, cr.state, data={"version": str(written), "report": str(rpath)})

    def reject(self, cr: Optional[CR], who: str) -> Reply:
        if cr is None:
            return Reply(render.t(self._lang, "no_cr"))
        if cr.state not in OPEN_STATES:
            return Reply(render.t(cr.lang, "approve_blocked_state", cr=cr.id, state=cr.state), cr.id, cr.state)
        decision = {"decision": "rejected", "who": who, "ts": utc_now()}
        ok, rpath, bad = self._write_report(cr, decision, None)
        cr.log.event("decision", who, decision="rejected")
        cr.state = "REJECTED"
        self.active = None
        if not ok:
            return Reply(render.t(cr.lang, "report_rejected", cr=cr.id, bad=", ".join(bad[:5])), cr.id, cr.state)
        return Reply(render.t(cr.lang, "rejected", cr=cr.id, who=who, report=self._rel(rpath)), cr.id, cr.state,
                     data={"report": str(rpath)})

    # ================================================================ internals
    def _apply_plan(self, cr: CR) -> None:
        cr.sandbox.reset()
        cr.sandbox.apply(cr.plan.ops)
        cr.log.event("diff", "agent", format="RFC 6902 JSON Patch", ops=cr.plan.ops, words=cr.plan.words,
                     classification=cr.plan.classification)
        cr.area = self._area(cr)
        self._save_sandbox(cr)

    def _area(self, cr: CR) -> dict:
        a = aff.affected_area(cr.sandbox.index, cr.plan.seeds, cr.plan.seed_edges)
        summary = {k: v for k, v in a.items() if k not in ("nodes", "edges")}
        cr.log.event("tool_call", "agent", tool="find_affected_area", inputs={"seeds": cr.plan.seeds},
                     outputs={**summary, "nodes": a["nodes"]})
        return a

    def _confirmation_payload(self, cr: CR) -> dict:
        """Short confirmation: the change, the area, low-confidence items, values that will be used, next.
        The long part (full item list, bounds, control loops) goes to `details` (collapsed in the panel)."""
        lang = cr.lang
        low = self.low_confidence(cr)
        cr.stored_list = self._values_preview(cr)
        if cr.stored_list:                       # shown to the engineer (and in the report even if rejected now)
            cr.log.event("values_preview", "agent", values_used=cr.stored_list)
        msg = [render.t(lang, "confirm_head_short", cr=cr.id),
               render.change_line(cr.plan.words, lang),
               render.t(lang, "area_short", n=cr.area["n_items"])]
        if low:
            msg += ["", render.t(lang, "conf_first", n=len(low))] + [f"- {render.conf_row(r)}" for r in low]
        if cr.stored_list:
            msg += ["", render.t(lang, "values_used")] + [f"- {render.stored_row(x, lang)}" for x in cr.stored_list]
        msg += ["", render.t(lang, "confirm_next_short", cr=cr.id)]
        details = "\n".join([render.change_text(cr.plan.words, cr.plan.classification, lang), "",
                              render.area_text(cr.area, lang), "", render.items_list(cr.sandbox.index, cr.area, lang)])
        return {"ok": True, "cr_id": cr.id, "state": cr.state, "classification": cr.plan.classification,
                "diff": cr.plan.ops, "words": cr.plan.words, "low_confidence": low, "values_used": cr.stored_list,
                "area": {k: v for k, v in cr.area.items() if k not in ("nodes", "edges")}, "message": "\n".join(msg),
                "details": details}

    def _resolver(self, cr: CR) -> Resolver:
        return Resolver(cr.sandbox.index, cr.base_index or self.base_gi, cr.plan, cr.intent, self.plant, cr.plant_answers)

    def _ctx(self, cr: CR) -> Ctx:
        return Ctx(cr.base_index or self.base_gi, cr.sandbox.index, cr.plan, cr.intent, cr.area, self._resolver(cr))

    def _values_preview(self, cr: CR) -> list[dict]:
        """Stored and reference values the quick check will use (S1, S2, ...); the engineer can change them."""
        self.plant.reload()
        ctx = self._ctx(cr)
        v = Values(ctx)
        seen: set = set()
        rows: list[dict] = []
        keys_line = ["flow_rate", "expected_flow", "length", "fluid", "existing_nps", "inside_diameter_existing",
                     "inside_diameter", "roughness", "velocity_limit", "dp_limit"]
        refs: list[tuple[tuple, str]] = []
        for s in plan_quick(ctx, _Ids()):
            refs += [(nd.ref, nd.key) for nd in s.needs]
        if cr.plan.line is not None and cr.intent.kind in ("resize_line", "open_valve"):
            refs += [(ctx.line_ref(), k) for k in keys_line]
        for ref, key in refs:
            ident = (("plant",), key) if key in PLANT_LEVEL else (ref, key)
            if ident in seen:
                continue
            seen.add(ident)
            p = v.raw(ref, key)
            if p is None or p.get("source") not in ("engineer", "reference", "rule"):
                continue
            if p.get("source") == "engineer" and not str(p.get("method", "")).startswith("stored"):
                continue                       # stated in this request (e.g. the old size): not a stored value
            label = "plant" if key in PLANT_LEVEL else (cr.sandbox.index.label(ref[1]) if ref[0] == "node"
                                                         else v.item(ref))
            rows.append({"sid": f"S{len(rows) + 1}", "key": key, "ref": [ref[0], ref[1] if ref[0] == "node" else list(ref[1])],
                         "item": label, "value": p["value"], "unit": p.get("unit", ""), "source": source_text(p)})
        return rows

    def _run_pipeline(self, cr: CR) -> dict:
        """(Re-)run the affected-area search, the quick check and the triggered deep checks; card if data is missing."""
        cr.area = self._area(cr)
        self.plant.reload()
        ctx = self._ctx(cr)
        results, needs, stage = evaluate(ctx)
        cr.stage = stage
        for r in results:
            cr.log.event("tool_call", "agent", tool=r["tool"], check=r["id"], name=r["name"], item=r["item"],
                         what_if=r["what_if"], inputs=r["inputs"], outputs=r["outputs"], verdict=r["verdict"],
                         reason=r["reason"], missing=r["missing"], formula=r["formula"], references=r["references"],
                         tier=r["tier"], trigger=r["trigger"])
        shown = [r for r in results if r.get("show", True)]
        cr.results = [r for r in shown if not r["what_if"]]
        cr.whatif = [r for r in shown if r["what_if"]]
        cr.not_run = [r for r in shown if r["verdict"] == NOT_RUN]
        cr.log.event("verdict", "agent", verdicts={r["id"]: r["verdict"] for r in shown}, stage=stage)
        lang = cr.lang
        parts = [render.t(lang, "results_head", cr=cr.id)]
        cr.graph_search = render.graph_search(ctx, lang)
        if cr.graph_search:
            parts.append(cr.graph_search)
        if cr.results:
            parts.append(render.results_table(cr.results))
        if cr.whatif:
            parts += ["", render.t(lang, "whatif_head"), render.whatif_list(cr.whatif)]
        cont = render.continues_text(cr.area, lang)
        if cont:
            parts += ["", cont]
        if needs:
            card = build_card(cr.id, len(cr.cards) + 1, needs, lang, stage)
            cr.cards.append(card)
            cr.state = "AWAITING_DATA"
            cr.log.event("card", "agent", card_id=card["card_id"], status="open", card=card)
            parts += ["", render.t(lang, "next_card_quick" if stage == "quick" else "next_card_deep", n=len(needs))]
            if self.demo is not None:
                parts.append(render.t(lang, "demo_hint"))
        else:
            cr.state = "CHECKED"
            fails = [r for r in cr.results if r["verdict"] == "FAIL"]
            parts += ["", render.t(lang, "next_blocked_fail", cr=cr.id, n=len(fails)) if fails
                      else render.t(lang, "next_approve", cr=cr.id)]
        return {"state": cr.state, "results": cr.results, "what_if": cr.whatif, "card": cr.card, "stage": stage,
                "message": "\n".join(parts), "details": render.items_list(cr.sandbox.index, cr.area, lang)}

    def _write_report(self, cr: CR, decision: dict, version: Optional[Path]) -> tuple[bool, Path, list[str]]:
        gi = self.base_gi
        items = aff.summary_items(cr.sandbox.index, cr.area) if cr.area else []
        d = {
            "cr_id": cr.id, "sheet": gi.sheet_id, "base_graph": cr.base_src or self._rel(self.graph_path),
            "classification": cr.plan.classification, "created": cr.created,
            "change_text": render.change_text(cr.plan.words, cr.plan.classification, "en"),
            "n_ops": len(cr.sandbox.ops), "area": cr.area, "items": items, "checks": cr.results, "whatif": cr.whatif,
            "answers": cr.answers, "decision": decision, "version": self._rel(version) if version else None,
            "kind": cr.intent.kind, "loops": cr.area.get("control_loops", []),
            "pssr": pssr(cr.intent.kind, cr.results, cr.whatif, cr.area.get("control_loops", []), cr.id),
            "demo": cr.demo_used, "not_run": cr.not_run, "graph_search": cr.graph_search,
            "continues": cr.area.get("continues", []), "values_used": cr.stored_list,
        }
        text = build_report(d)
        idents = [cr.id, "RFC 6902", gi.sheet_id, d["base_graph"], self._rel(self.graph_path), d["version"] or ""]
        idents += [gi.label(n) for n in gi.nodes] + list(gi.nodes) + list(gi.edges)
        idents += [c["card_id"] for c in cr.cards]
        idents += [e["line_no"]["value"] for e in self.base["edges"] if e["line_no"].get("value")]
        bad = verify_report(text, cr.log.events(), idents)
        path = self.reports_dir / f"{cr.id}.md"
        if bad:
            cr.log.event("report_rejected", "agent", unmatched_numbers=bad)
            cr.log.event("error", "agent", error="report verification failed", unmatched_numbers=bad)
            log.error("%s report rejected, unmatched numbers: %s", cr.id, bad)
            return False, path, bad
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        cr.log.event("report", "agent", path=self._rel(path), verified=True)
        return True, path, []

    def latest_version_path(self) -> Optional[Path]:
        """Latest approved or review version of this sheet; versions built on demo data are skipped."""
        sheet = sheet_name(self.graph_path)
        nums = sorted((int(p.stem.rsplit("_v", 1)[1]) for p in self.graphs_dir.glob(f"{sheet}_v*.json")
                       if p.stem.rsplit("_v", 1)[-1].isdigit()), reverse=True)
        for n in nums:
            p = self.graphs_dir / f"{sheet}_v{n}.json"
            if not is_demo_version(p.with_suffix(".meta.json")):
                return p
        return None

    def _latest_base(self) -> tuple[dict, str]:
        """Latest non-demo approved / review version of this sheet under graphs_dir, else the original graph."""
        p = self.latest_version_path()
        if p is not None:
            return load_graph(p), self._rel(p)
        return self.base, self._rel(self.graph_path)

    # ================================================================ confidence, stored values, demo, review
    def low_confidence(self, cr: CR) -> list[dict]:
        """Items of the affected area read with confidence < 0.8 and not confirmed by the engineer,
        on the latest graph (review fixes included)."""
        latest, _ = self._latest_base()
        gi = GraphIndex(latest)
        nodes = [n for n in cr.area.get("nodes", []) if n in gi.nodes]
        edges = [e for e in cr.area.get("edges", []) if e in gi.edges]
        return low_confidence(gi, nodes, edges)

    def set_stored(self, cr: Optional[CR], answers: dict[str, str], who: str) -> Reply:
        """'S1 = value': change a stored or reference value listed at confirmation (stored as engineer)."""
        if cr is None:
            return Reply(render.t(self._lang, "no_cr"))
        if cr.state != "AWAITING_CONFIRMATION":
            return Reply(render.t(cr.lang, "stored_after_confirm", cr=cr.id), cr.id, cr.state)
        by_sid = {x["sid"]: x for x in cr.stored_list}
        done, errs = [], []
        for sid, raw in answers.items():
            row = by_sid.get(sid)
            if row is None:
                errs.append(f"{sid}: not listed")
                continue
            f = FIELDS[row["key"]]
            unit = row["unit"] or f.unit
            fld = {"field": row["key"], "unit": unit,
                   "range": {"min": f.min, "max": f.max} if f.input_type == "number" else None}
            val, err = validate_answer(fld, raw)
            if err:
                errs.append(f"{sid}: {err}")
                continue
            ref = ("node", row["ref"][1]) if row["ref"][0] == "node" else ("line", tuple(row["ref"][1]))
            old = row["value"]
            self.plant.put(row["key"], ref, row["item"], val, unit, who, cr.id)
            cr.log.event("stored_value_changed", who, field=row["key"], item=row["item"], old=old, value=val, unit=unit)
            done.append(f"{row['item']} {render.field_name(row['key'], cr.lang)}: {val} {'' if unit in ('-', '') else unit}".strip())
        out = self._confirmation_payload(cr)
        head = render.t(cr.lang, "stored_changed", n=len(done)) + ("\n" + "\n".join(done) if done else "")
        if errs:
            head += "\n" + render.t(cr.lang, "stored_errors") + " " + "; ".join(errs)
        return Reply(head + "\n\n" + out["message"], cr.id, cr.state, data=out, details=out["details"])

    def load_demo(self, cr: Optional[CR]) -> Reply:
        """Fill the open card with the illustrative demo values of this sheet (labelled everywhere)."""
        if self.demo is None:
            return Reply(render.t(self._lang, "demo_none"), cr.id if cr else None, cr.state if cr else None)
        if cr is None or cr.card is None:
            return Reply(render.t(self._lang, "demo_no_card"), cr.id if cr else None, cr.state if cr else None)
        vals = self.demo.get("values", {})
        answers = []
        for f in open_fields(cr.card):
            v = vals.get(f"{f['field']}@{f['item_tag']}", vals.get(f["field"]))
            if v is not None:
                answers.append({"field_id": f["field_id"], "value": str(v)})
        cr.log.event("demo_data", "agent", n=len(answers), file=self._rel(DEMO_FILE))
        card = cr.card
        out = self.tool_record_engineer_answers(cr.id, answers, self.demo.get("by", "demo"), check_text=False, demo=True)
        lang = cr.lang
        head = render.t(lang, "demo_loaded", n=out["accepted"])
        if "pipeline" in out:
            return Reply(head + "\n\n" + out["pipeline"]["message"], cr.id, cr.state, cr.card, out,
                         details=out["pipeline"].get("details", ""))
        return Reply(head + "\n" + render.t(lang, "card_left", n=out["open"], card=card["card_id"]), cr.id, cr.state,
                     card, out)

    def rebase_open_crs(self) -> list[str]:
        """After review fixes: rebuild change requests not yet confirmed on the latest graph."""
        latest, src = self._latest_base()
        done = []
        for cr in self.crs.values():
            if cr.state != "AWAITING_CONFIRMATION":
                continue
            gi = GraphIndex(latest)
            plan = build_plan(gi, cr.intent, cr.id)
            if not plan.ok:
                continue
            cr.base_index, cr.base_src, cr.plan = gi, src, plan
            cr.sandbox = Sandbox(latest, self.graph_path)
            cr.log.event("rebased", "agent", base_graph=src, reason="drawing review fixes")
            self._apply_plan(cr)
            done.append(cr.id)
        return done

    def latest_graph(self) -> tuple[dict, Optional[str]]:
        """The graph the agent works on: latest non-demo version (review fixes included), else the original."""
        p = self.latest_version_path()
        return (load_graph(p), p.name) if p is not None else (self.base, None)

    def review(self, fixes: list[dict], who: str) -> dict:
        """Apply drawing-review actions (correct / fix / undo) and write them as a new graph version."""
        from .review import apply_fixes, read_log, review_log_path, save_review

        sheet = sheet_name(self.graph_path)
        base, src = self._latest_base()
        graph, entries = apply_fixes(base, fixes, who, read_log(review_log_path(self.out, sheet)))
        path = save_review(self.out, sheet, src, graph, entries, who)
        rebased = self.rebase_open_crs()
        for cr in self.crs.values():
            if cr.state in OPEN_STATES:
                cr.log.event("drawing_review", who, version=self._rel(path),
                             fixes=[{k: e[k] for k in ("kind", "id", "field", "action")} for e in entries])
        gi = GraphIndex(graph)
        low = low_confidence(gi, list(gi.nodes), list(gi.edges))
        return {"ok": True, "version": path.name, "entries": entries, "graph": graph, "low_count": len(low),
                "rebased": rebased}

    def _save_sandbox(self, cr: CR) -> None:
        cr.sandbox.save(self.sandbox_dir / f"{cr.id}.json")
        (self.sandbox_dir / f"{cr.id}.patch.json").write_text(json.dumps(cr.sandbox.ops, indent=1, ensure_ascii=False),
                                                               encoding="utf-8")
        cr.log.event("sandbox", "agent", path=self._rel(self.sandbox_dir / f"{cr.id}.json"), n_ops=len(cr.sandbox.ops))

    def _under_repo(self, p: Path) -> bool:
        try:
            p.resolve().relative_to(REPO)
            return True
        except ValueError:
            return False

    def _rel(self, p: Optional[Path]) -> str:
        if p is None:
            return ""
        try:
            return p.resolve().relative_to(REPO).as_posix()
        except ValueError:
            return p.as_posix()

    def _problem_text(self, prob: dict) -> str:
        args = {k: (", ".join(v) if isinstance(v, list) else v) for k, v in prob.items() if k != "key"}
        return render.t(self._lang, prob.get("key", "not_understood"), **args)

    def _status_text(self, cr: Optional[CR]) -> str:
        if cr is None:
            return render.t(self._lang, "no_cr")
        s = self.tool_get_status(cr.id)
        return render.t(cr.lang, "state", cr=cr.id, state=cr.state) + "\n" + json.dumps(s, ensure_ascii=False)

    # ---------------------------------------------------------------- reply helpers (offline)
    def _reply_create(self, it: ChangeIntent, who: str, text: str) -> Reply:
        if it.target.startswith("?"):
            sugg = it.target[1:].split("|")
            self.pending_suggestion = ChangeIntent(it.kind, sugg[0], it.side, it.from_nps, it.to_nps, it.same_attributes, text)
            return Reply(render.t(self._lang, "tag_suggest", target=text, suggestions=", ".join(sugg)) +
                         ("\nReply 'yes' to use " if self._lang == "en" else "\nاكتب 'نعم' لاستخدام ") + sugg[0] + ".")
        if not it.target:
            return Reply(render.t(self._lang, "not_understood"))
        out = self.tool_create_change_request(it.kind, it.target, it.side, it.from_nps, it.to_nps, it.same_attributes,
                                              text, who)
        if not out["ok"]:
            return Reply(out["message"])
        return Reply(out["message"], out["cr_id"], out["state"], data=out, details=out.get("details", ""))

    def _reply_correct(self, cr: CR, it: ChangeIntent, who: str, text: str) -> Reply:
        if it.target.startswith("?"):
            it.target = ""
        out = self.tool_correct_change_request(cr.id, who, kind=it.kind or None, target=it.target or None,
                                               side=it.side, from_nps=it.from_nps, to_nps=it.to_nps,
                                               same_attributes=it.same_attributes or None)
        return Reply(out["message"], cr.id, cr.state, data=out, details=out.get("details", ""))

    def _reply_record(self, cr: Optional[CR], answers: list[dict], who: str, check_text: bool) -> Reply:
        if cr is None or cr.card is None:
            return Reply(render.t(self._lang, "no_cr") if cr is None else render.t(cr.lang, "state", cr=cr.id, state=cr.state),
                         cr.id if cr else None, cr.state if cr else None)
        card = cr.card
        out = self.tool_record_engineer_answers(cr.id, answers, who, check_text=check_text)
        lang = cr.lang
        if "pipeline" in out:
            head = render.t(lang, "answers_ok", cr=cr.id, n=out["accepted"])
            return Reply(head + "\n\n" + out["pipeline"]["message"], cr.id, cr.state, cr.card, out,
                         details=out["pipeline"].get("details", ""))
        parts = [render.t(lang, "answers_ok", cr=cr.id, n=out["accepted"])]
        if out["refused"]:
            bad = [f["field_id"] for f in card["fields"] if f.get("error")]
            parts.append(render.t(lang, "card_errors", n=out["refused"], ids=", ".join(bad)))
        parts.append(render.t(lang, "card_left", n=out["open"], card=card["card_id"]))
        return Reply("\n".join(parts), cr.id, cr.state, card, out)

    # ---------------------------------------------------------------- LLM tool loop
    def _execute_tool(self, name: str, args: dict, who: str) -> dict:
        schema = next((t["input_schema"] for t in TOOLS if t["name"] == name), None)
        if schema is None:
            return {"error": f"unknown tool {name}"}
        try:
            jsonschema.validate(args, schema)
        except jsonschema.ValidationError as exc:
            return {"error": f"invalid input: {exc.message}"}
        try:
            if name == "create_change_request":
                out = self.tool_create_change_request(text=self._last_engineer_text, who=who, **args)
            elif name == "correct_change_request":
                out = self.tool_correct_change_request(who=who, **args)
            elif name == "find_affected_area":
                out = self.tool_find_affected_area(args["cr_id"])
            elif name == "ask_missing_data":
                out = self.tool_ask_missing_data(args["cr_id"])
            elif name == "record_engineer_answers":
                out = self.tool_record_engineer_answers(args["cr_id"], args["answers"], who, check_text=True)
                cr = self.crs.get(args["cr_id"])
                if cr is not None and "pipeline" in out:
                    self._rendered.append(out["pipeline"]["message"])
                elif cr is not None and cr.card is not None:
                    self._rendered.append(render.card_form(cr.card, cr.lang))
            elif name == "run_checks":
                out = self.tool_run_checks(args["cr_id"])
            elif name == "run_what_if":
                out = self.tool_run_what_if(args["cr_id"])
            else:
                out = self.tool_get_status(args.get("cr_id"))
        except KeyError as exc:
            return {"error": f"unknown change request {exc}"}
        if name in ("create_change_request", "correct_change_request") and out.get("message"):
            self._rendered.append(out["message"])
        return out

    def _llm_turn(self, text: str, who: str) -> Reply:
        assert self.llm is not None
        st = self.tool_get_status()
        ctx = f"[context: sheet {self.base_gi.sheet_id}; latest CR: {json.dumps(st, ensure_ascii=False)}]"
        self.llm_messages.append({"role": "user", "content": [{"type": "text", "text": text},
                                                               {"type": "text", "text": ctx}]})
        self._rendered = []
        final_text = ""
        for _ in range(8):
            turn = self.llm.respond(SYSTEM_PROMPT, self.llm_messages, TOOLS)
            self.llm_messages.append({"role": "assistant", "content": turn.assistant_content or [{"type": "text", "text": turn.text or "."}]})
            final_text = turn.text or final_text
            if not turn.tool_calls:
                break
            results = []
            for tc in turn.tool_calls:
                out = self._execute_tool(tc.name, tc.input, who)
                results.append({"type": "tool_result", "tool_use_id": tc.id,
                                "content": json.dumps(out, ensure_ascii=False, default=str)[:20000],
                                **({"is_error": True} if "error" in out else {})})
            self.llm_messages.append({"role": "user", "content": results})
        cr = self._cr(None)
        if cr is not None:
            cr.log.event("agent_message", "agent", text=final_text)
        body = "\n\n".join([x for x in [final_text.strip()] + self._rendered if x])
        return Reply(body or render.t(self._lang, "not_understood"), cr.id if cr else None, cr.state if cr else None,
                     cr.card if cr else None)
