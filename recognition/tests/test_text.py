"""NLP classification and text-to-graph linking (pure Python: runs on the agent venv).

  .venv/Scripts/python.exe -m pytest recognition/tests -q
Strings are as printed on PID2Graph OPEN100/7 (hand-read, simulation/data/sheet7_tags.json) and common forms.
"""
from __future__ import annotations

import pytest

from recognition import nlp, text_link

CASES = [
    ("ACW-PU-211A", "equipment_tag"), ("FWS-PU-170B", "equipment_tag"), ("ACW-TK-212", "equipment_tag"),
    ("ACW-AXC-210", "equipment_tag"), ("P-101", "equipment_tag"), ("P-201A", "equipment_tag"),
    ("TK-201", "equipment_tag"), ("STR-201", "equipment_tag"),
    ("PIT 210208", "instrument_tag"), ("TE 211212A", "instrument_tag"), ("LIT 212205", "instrument_tag"),
    ("LG 212204", "instrument_tag"), ("MOV 2111", "instrument_tag"), ("FT XXX", "instrument_tag"),
    ("FCV-231", "instrument_tag"), ("PT 1007A", "instrument_tag"), ("FV-101", "instrument_tag"),
    ("SIZE-ACW-210146-SPEC-HC-X", "line_number"), ("SIZE-ACW-210148-HC-X", "line_number"),
    ('6"-CW-1001-A1', "line_number"),
    ("DN125  PVC  PN10", "line_spec"), ("DN50 SS316 PN16", "line_spec"),
    ("ACW PID 210-2 (F-1)", "drawing_reference"), ("WTS PID 160-1", "drawing_reference"),
    ("TBS-240-1", "drawing_reference"),
    ("CW-ENG-0042", "drawing_metadata"), ("OPEN 100", "drawing_metadata"), ("SHEET 1 OF 1", "drawing_metadata"),
    ("DN125", "pipe_size"), ("3 in", "pipe_size"), ("10 bar", "pressure"), ("SET 10 BARG", "setpoint"),
    ("N.C.", "valve_state"), ("LUBE OIL COOLER", "equipment_description"), ("XXX", "placeholder"),
]


@pytest.mark.parametrize("text,cat", CASES)
def test_category(text, cat):
    assert nlp.classify(text)[0] == cat


def test_parsed_fields():
    p = nlp.classify("DN125 PVC PN10")[1]
    assert (p["nominal_dn"], p["material"], p["pn"], p["review"]) == (125, "PVC", 10, True)
    p = nlp.classify("ACW PID 210-2 (F-1)")[1]
    assert (p["system"], p["drawing"], p["grid"]) == ("ACW", "210-2", "F-1")
    p = nlp.classify("FT XXX")[1]
    assert p["number"] is None and p["review"] is True
    assert nlp.classify("STR-201")[1]["equipment_type"] == "strainer"
    assert nlp.classify('6"-CW-1001-A1')[1]["size_in"] == 6.0
    assert abs(nlp.classify("SET 10 BARG")[1]["setpoint"]["si_value"] - 1000) < 1e-9


def _graph():
    pipe = {"id": "e1", "from": "a", "from_port": "p0", "to": "b", "to_port": "p0", "kind": "pipe",
            "line_no": {"value": None, "source": "model"},
            "props": {"polyline_px": {"value": [[100, 500], [100, 900]], "source": "model"}}}
    nodes = [
        {"id": "i1", "type": "instrument", "bbox_px": [200, 200, 240, 240], "tag": {"value": None, "source": "model"},
         "state": {"value": None, "source": "assumption"}, "props": {}},
        {"id": "v1", "type": "valve", "bbox_px": [300, 300, 330, 320], "tag": {"value": None, "source": "model"},
         "state": {"value": "open", "source": "assumption"}, "props": {}},
        {"id": "p1", "type": "pump", "bbox_px": [500, 500, 600, 560], "tag": {"value": None, "source": "model"},
         "state": {"value": "running", "source": "assumption"}, "props": {}},
    ]
    return {"nodes": nodes, "edges": [pipe]}


def _text(text, box, conf=0.9, rotation=0):
    cat, parsed = nlp.classify(text)
    return {"text": text, "box": box, "confidence": conf, "rotation": rotation, "category": cat, "parsed": parsed}


def test_link_writes_tags_line_numbers_and_specs_with_ocr_source():
    g = _graph()
    texts = [_text("PIT 210208", [205, 210, 235, 230]),                    # inside the bubble
             _text("ACW-PU-211A", [520, 570, 590, 585]),                   # under the pump
             _text("N.C.", [335, 300, 350, 310]),                          # beside the valve
             _text("SIZE-ACW-210146-SPEC-HC-X", [110, 600, 120, 800], rotation=90),
             _text("DN125 PVC PN10", [70, 820, 95, 890], conf=0.8, rotation=90)]
    s = text_link.apply_to_graph(g, texts)
    n = {x["id"]: x for x in g["nodes"]}
    assert n["i1"]["tag"] == {"value": "PIT 210208", "source": "ocr", "confidence": 0.9, "method": "ocr:instrument_tag"}
    assert n["p1"]["tag"]["value"] == "ACW-PU-211A"
    assert n["v1"]["state"]["value"] == "normally closed" and n["v1"]["state"]["source"] == "ocr"
    e = g["edges"][0]
    assert e["line_no"]["value"] == "SIZE-ACW-210146-SPEC-HC-X" and e["line_no"]["source"] == "ocr"
    assert e["props"]["nominal_dn"]["value"] == 125 and e["props"]["material"]["value"] == "PVC"
    assert e["props"]["pressure_rating"]["value"] == "PN10"
    assert "nps" not in e["props"]                 # no DN -> NPS conversion is assumed
    assert s["fields_written"] >= 6 and g["recognition"]["text"]["linked"] == 5


def test_closest_text_wins_and_the_other_is_an_alternative():
    g = _graph()
    texts = [_text("PIT 210208", [205, 210, 235, 230]), _text("PIT 210209", [245, 210, 270, 230])]
    text_link.apply_to_graph(g, texts)
    tag = g["nodes"][0]["tag"]
    assert tag["value"] == "PIT 210208" and tag["alternatives"] == ["PIT 210209"]
    assert texts[1]["link"]["applied"] is False


def test_a_drawing_value_is_never_overwritten():
    g = _graph()
    g["nodes"][0]["tag"] = {"value": "PIT 1", "source": "engineer"}
    texts = [_text("PIT 210208", [205, 210, 235, 230])]
    text_link.apply_to_graph(g, texts)
    assert g["nodes"][0]["tag"]["value"] == "PIT 1" and texts[0]["link"]["applied"] is False
