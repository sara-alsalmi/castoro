"""Castoro recognition: a P&ID image in, a graph.json (simulation/schema/graph.schema.json) out.

Stages (one module each):
    vision.py    YOLO v5 symbols + Structure U-Net v3 lines, points and symbol regions
    rules.py     drawing-frame filter, tank-fragment merge, low-confidence tank/pump rule
    trace.py     pipe tracing on the U-Net line mask -> PID2Graph-style graph
    ocr.py       PaddleOCR on tiles, three rotations, bubble re-read
    nlp.py       what each text is (tag, line number, line spec, ...) and what it carries
    text_link.py tags and line specs attached to symbols and pipes
    to_graph.py  PID2Graph-style graph + text -> graph.json (the converter used for reference graphs)
    run.py       the command line and the function the agent server calls

Weights are not in git: see recognition/weights/README.md.
"""
