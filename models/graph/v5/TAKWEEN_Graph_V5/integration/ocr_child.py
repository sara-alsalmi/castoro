"""Local Mac helper: the same PaddleOCR call as takween_pipeline.run_ocr, in its own process.

PaddlePaddle and TensorFlow hang or crash when loaded into one Python process on macOS,
and the pipeline loads both (OCR, then VGG16). Running OCR here keeps them apart.
Usage: python ocr_child.py <grayscale sheet png> <items json out>
"""
import json
import sys

import cv2
import numpy as np
from paddleocr import PaddleOCR


def parse_ocr_result(result):
    # copy of takween_pipeline.parse_ocr_result
    texts, scores, polys = result["rec_texts"], result["rec_scores"], result["rec_polys"]
    if not (len(texts) == len(scores) == len(polys)):
        raise ValueError("PaddleOCR returned mismatched text, score and polygon counts")
    items = []
    for txt, cf, poly in zip(texts, scores, polys):
        xy = np.asarray(poly, dtype=float).reshape(-1, 2)
        if not len(xy) or not np.isfinite(xy).all():
            raise ValueError("Invalid OCR polygon")
        items.append({"text": str(txt), "box": [float(xy[:, 0].min()), float(xy[:, 1].min()),
                                                float(xy[:, 0].max()), float(xy[:, 1].max())],
                      "confidence": float(cf)})
    return items


def main(img_path, out_path):
    model_img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
    if model_img is None:
        raise SystemExit(f"cannot read {img_path}")
    ocr = PaddleOCR(lang="en", device="cpu", enable_mkldnn=False,
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False)
    rgb = cv2.cvtColor(model_img, cv2.COLOR_GRAY2BGR)
    items = []
    for result in ocr.predict(rgb):
        items.extend(parse_ocr_result(result))
    with open(out_path, "w") as f:
        json.dump(items, f)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
