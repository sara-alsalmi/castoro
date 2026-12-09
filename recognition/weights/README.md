# Model weights (not committed)

| File | Model | Bytes | SHA-256 |
|---|---|---|---|
| `yolo_final_all9.pt` | YOLO26m v5, 7 symbol classes, fine-tuned on OPEN100 drawings 0, 1, 2, 4, 5, 6, 7, 9, 11 | 44,117,657 | `0560f9d52620354659aaca0d32a86d361260dc952387aeb6b58878eed3a5309d` |
| `structure_unet_v3_all12.pt` | Structure U-Net v3 (ResNet-34; lines, points, symbols), trained on all 12 OPEN100 drawings | 97,926,603 | `77707b46b1dea77fcb24a8f09b99f7ecb5017a114c0e7e28f18a2b29ee5c5e95` |

Get them with `recognition/.venv/Scripts/python.exe recognition/weights/fetch_weights.py`: it downloads both from
the team repository at commit `cad7f96` (`vision/weights/`) and keeps a file only if its size and SHA-256 match the
table (the same values as the team's `weights_manifest.py`).

PaddleOCR's own models (PP-OCRv5_server_det, en_PP-OCRv5_mobile_rec) are downloaded by PaddleOCR to `~/.paddlex`
on first use.
