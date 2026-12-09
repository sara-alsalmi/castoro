"""Create <stem>.candidate.json for one drawing from the real model weights.

Two phases, run in this order by the notebook:
  predict   takween_pipeline.py: YOLO + U-Net probability maps + VGG16 probabilities + OCR.
            Writes <stem>.takween.json, <stem>.features.npz and <stem>.predict.json (weight hashes).
  assemble  U-Net/VGG16 fusion decides crossing vs connector at junctions, Graph Reconstruction builds the
            lines and junctions, then repair (OCR tag claims) and schema validation write <stem>.candidate.json.
            The fusion weight and threshold come from development selection (chosen_fusion.json).

Ground truth is never an input to either phase. This file does not open any GraphML or annotation.

Usage (Kaggle, after the weights are attached):
  python generate_candidate.py --stage predict  --image 7.png --yolo yolo.pt --unet unet.pt --vgg16 vgg.keras --out candidates/
  python generate_candidate.py --stage assemble --image 7.png --fusion-json candidates/chosen_fusion.json --out candidates/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "integration"))

from graph.schema import validate_prediction  # noqa: E402


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_pipeline(image, yolo, unet, vgg16, out_dir):
    cmd = [sys.executable, str(HERE / "integration" / "takween_pipeline.py"),
           "--image", str(image), "--yolo", str(yolo), "--unet", str(unet), "--out", str(out_dir)]
    if vgg16:
        cmd += ["--vgg16", str(vgg16)]
    subprocess.run(cmd, check=True)
    return Path(out_dir) / f"{Path(image).stem}.takween.json"


def reconstruct_doc(doc, features_path, image_path, fusion):
    """Replace lines and junction points by Graph Reconstruction output, with U-Net/VGG16 fusion at junctions.

    fusion: {"weight": w or None (VGG16 only), "threshold": t}. Returns (new_doc, reconstruction_info).
    """
    import cv2
    import numpy as np
    import candidate_reconstruction as CR

    feats = np.load(features_path)
    gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise RuntimeError(f"cannot read image {image_path}")
    if feats["crossing"].shape != gray.shape:
        raise RuntimeError(f"features shape {feats['crossing'].shape} does not match image {gray.shape}")
    unet_mask = ((feats["line_prob"].argmax(0) > 0).astype(np.uint8)) * 255
    crossing = feats["crossing"]

    def crossing_prob(y, x):
        iy, ix = int(round(y)), int(round(x))
        if 0 <= iy < crossing.shape[0] and 0 <= ix < crossing.shape[1]:
            return float(crossing[iy, ix])
        return 0.0

    boxes = [{"box": tuple(float(v) for v in s["box"]), "cls": s["class"],
              "conf": float(s.get("score", 1.0))} for s in doc.get("symbols", [])]
    lines, points, rep, _full = CR.reconstruct_for_candidate(gray, boxes, unet_mask=unet_mask,
                                                             crossing_prob=crossing_prob)
    unet_points = [tuple(float(v) for v in row) for row in feats["points"]]
    point_vgg = feats["point_vgg"] if bool(feats["vgg16_used"]) else None
    fused_points = CR.fuse_junctions(points, unet_points, point_vgg, crossing, fusion["weight"],
                                     fusion["threshold"])
    new = dict(doc)
    new["lines"] = lines
    new["points"] = fused_points
    info = {"applied": True, "fusion_weight": fusion["weight"], "fusion_threshold": fusion["threshold"],
            "vgg16_used": bool(feats["vgg16_used"]), "reconstruction_report": rep["reconstruction_report"],
            "lines": rep["lines"], "junctions": rep["points"],
            "unverified_junctions": rep["unverified_junctions"],
            "junctions_rejected_by_fusion": sum(1 for p in fused_points if p["fusion"]["decision"].startswith("crossing rejected"))}
    return new, info


def make_candidate(takween_json, out_dir, provenance, features=None, image=None, fusion=None):
    """takween_json -> candidate. With features, image and fusion, Graph Reconstruction and fusion run first."""
    from repair_and_audit import repair  # post-processing only; no ground-truth code runs here

    doc = json.loads(Path(takween_json).read_text(encoding="utf-8"))
    if doc.get("pipeline", {}).get("ground_truth_used") is not False:
        raise RuntimeError("takween output does not declare ground_truth_used=false; refusing")
    recon = {"applied": False, "reason": "no features/fusion supplied"}
    if features is not None:
        if image is None or fusion is None:
            raise RuntimeError("reconstruction needs image and fusion settings; refusing to continue without them")
        doc, recon = reconstruct_doc(doc, features, image, fusion)
    candidate = repair(doc)
    candidate["pipeline"] = dict(candidate.get("pipeline", {}), ground_truth_used=False,
                                 status="candidate_requires_engineer_review", reconstruction=recon)
    errors = validate_prediction(candidate)
    if errors:
        raise ValueError("candidate fails the Graph Builder schema: " + "; ".join(errors[:10]))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stem = Path(takween_json).name.replace(".takween.json", "")
    cand_path = out / f"{stem}.candidate.json"
    cand_path.write_text(json.dumps(candidate, indent=1), encoding="utf-8")
    prov = dict(provenance, candidate=cand_path.name, candidate_sha256=sha256(cand_path),
                ground_truth_used=False, reconstruction=recon)
    (out / f"{stem}.provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")
    return cand_path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=["predict", "assemble"], required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--yolo")
    ap.add_argument("--unet")
    ap.add_argument("--vgg16")
    ap.add_argument("--fusion-json", help="chosen_fusion.json from development selection (assemble stage)")
    a = ap.parse_args(argv)
    stem = Path(a.image).stem
    out = Path(a.out)
    if a.stage == "predict":
        for name, p in (("yolo", a.yolo), ("unet", a.unet)):
            if not p or not Path(p).exists():
                raise SystemExit(f"--{name} weights missing: {p}. Nothing is generated without them.")
        takween = run_pipeline(a.image, a.yolo, a.unet, a.vgg16, out)
        info = {"image": Path(a.image).name, "image_sha256": sha256(a.image),
                "weights": {"yolo": {"file": Path(a.yolo).name, "sha256": sha256(a.yolo)},
                            "unet": {"file": Path(a.unet).name, "sha256": sha256(a.unet)}}}
        if a.vgg16:
            info["weights"]["vgg16"] = {"file": Path(a.vgg16).name, "sha256": sha256(a.vgg16)}
        (out / f"{stem}.predict.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        print("predicted:", takween)
        return
    if not a.fusion_json or not Path(a.fusion_json).exists():
        raise SystemExit("assemble needs --fusion-json (chosen by development selection); none was given")
    fusion = json.loads(Path(a.fusion_json).read_text(encoding="utf-8"))
    takween = out / f"{stem}.takween.json"
    features = out / f"{stem}.features.npz"
    predict_info = json.loads((out / f"{stem}.predict.json").read_text(encoding="utf-8"))
    if not takween.exists() or not features.exists():
        raise SystemExit("assemble needs the predict stage output for this image")
    prov = dict(predict_info, source="takween_pipeline + reconstruction + fusion",
                fusion={"weight": fusion["weight"], "threshold": fusion["threshold"],
                        "selection": fusion.get("selection_scope")})
    path = make_candidate(takween, out, prov, features=features, image=a.image,
                          fusion={"weight": fusion["weight"], "threshold": fusion["threshold"]})
    print("candidate:", path)


if __name__ == "__main__":
    main()
