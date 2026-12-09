"""Targeted tank re-detection; no GT is read until predictions are saved."""
import json,copy,sys
from pathlib import Path
from integration_quality import iou,evaluate,validate_coordinates
from evaluate_integration import read_gt

def merge_tanks(old, fresh, overlap=.45):
    kept=[]
    for p in sorted(fresh,key=lambda s:-s["score"]):
        if all(iou(p["box"],q["box"])<overlap for q in kept):
            kept.append(p)
    # Fresh detections replace overlapping old tank hypotheses; unmatched originals remain.
    return kept+[p for p in old if all(iou(p["box"],q["box"])<overlap for q in kept)]

def detect(image,weights):
    import cv2
    from ultralytics import YOLO
    img=cv2.imread(str(image))
    h,w=img.shape[:2]
    model=YOLO(str(weights))
    names=model.names
    idx=next(i for i in range(len(names)) if names[i]=='tank')
    fresh=[]
    views=[(0,0,w,h)]
    # Original-size tiles cover tanks without upscaling them to the previous tile size.
    for size in (1500,2200):
        xs=sorted(set(range(0,max(1,w-size+1),size//2))|{max(0,w-size)})
        ys=sorted(set(range(0,max(1,h-size+1),size//2))|{max(0,h-size)})
        views.extend((x,y,min(w,x+size),min(h,y+size)) for y in ys for x in xs)
    for j,(x,y,x2,y2) in enumerate(views):
        r=model.predict(img[y:y2,x:x2],imgsz=2016,conf=.25,classes=[idx],verbose=False)[0]
        for b,s in zip(r.boxes.xyxy.tolist(),r.boxes.conf.tolist()):
            # Reject internal tile-edge truncations; full view still covers edges.
            if (x>0 and b[0]<8) or (y>0 and b[1]<8) or (x2<w and b[2]>x2-x-8) or (y2<h and b[3]>y2-y-8): continue
            box=[b[0]+x,b[1]+y,b[2]+x,b[3]+y]
            fresh.append(dict(box=box,score=s,**{"class":"tank","class_yolo":"tank","class_source":"multiscale_yolo","needs_review":True}))
        print(f"Tank pass {j+1}/{len(views)}",flush=True)
    return fresh
