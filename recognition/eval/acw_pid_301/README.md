# OCR test on ACW-PID-301

One test drawing made by the team in the OPEN100 drawing style (not seen by any model). Because the team drew it,
every text on it is known exactly, so it gives the OCR a ground truth that PID2Graph does not have.

| Text | Placed | Read exactly | Recall |
|---|---|---|---|
| Instrument tags (bubbles, HV 301250) | 6 | 6 | 1.000 |
| Line numbers (`6"-ACW-301102-PVC-PN10`) | 6 | 6 | 1.000 |
| Equipment tags (ACW-TK-301, ACW-PU-301A/B) | 4 | 4 | 1.000 |
| Notes, design data, titles | 43 | 41 | 0.953 |
| Grid labels | 32 | 30 | 0.938 |
| **All** | **91** | **87** | **0.956** |

Precision: 87 of 93 OCR boxes are an exact placed text (0.935); mean character error rate 0.029.
Misses: two grid letters, "EL 0.0 M" read as "EL O.O M", and "1 OF 1 REV A" read as two boxes.

Limits: one clean, computer-drawn drawing with a single font; real scanned sheets will score lower.
Read with the FAST OCR profile on CPU (1206 s).

Files: `ACW-PID-301.png` (the drawing), `draw_drawing.py` (makes it), `ocr_reading.json` (what the OCR read),
`score_ocr.py` (the scoring), `ocr_eval.json` (the result). Re-score:
`recognition/.venv/Scripts/python.exe recognition/eval/acw_pid_301/score_ocr.py recognition/eval/acw_pid_301/draw_drawing.py recognition/eval/acw_pid_301/ACW-PID-301.png recognition/eval/acw_pid_301/ocr_reading.json <out_dir>`
