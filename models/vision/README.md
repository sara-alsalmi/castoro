# Stage 02: Computer Vision (CV) and OCR

## Step 1: M1 symbol detection
- Tool: YOLO
- Output: a box and a type for each symbol (pump, valve, tank, instrument, ...)
- Latest version: YOLO26m fine-tuned on real OPEN100 drawings, `weights/yolo_final_all9.pt`
  (see `results/m1_cv9_holdout3/README.md`)

## Next steps, in order
1. M2 line detection: Structure U-Net (`structure_unet/`)
2. M3 crossing vs. junction: the points output of the Structure U-Net (connector and crossing)
3. M5 text reading: PaddleOCR (`../ocr/`)
