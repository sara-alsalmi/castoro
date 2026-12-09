"""Conservative tank protection and independent coordinate/evaluation checks."""
import math
from collections import Counter

def transform(values, sx, sy, inverse=False):
    if sx <= 0 or sy <= 0:
        raise ValueError("invalid scale")
    return [float(v) / s if inverse else float(v) * s
            for v,s in zip(values, [sx,sy]*(len(values)//2))]

def nearest_tag(symbols, xy, radius=260, margin=1.5):
    ranked=sorted((math.hypot(xy[0]-(b[0]+b[2])/2,xy[1]-(b[1]+b[3])/2),i)
                  for i,b in enumerate(symbols))
    if not ranked or ranked[0][0]>radius: return None
    if len(ranked)>1 and ranked[1][0]<=max(ranked[0][0],1)*margin: return None
    return ranked[0][1]

def tank_evidence(dets, items, names, min_conf=.9):
    """Unique tag ownership across ALL detections; conflicting tags abstain."""
    claims={}
    for e in items:
        kind=e.get("parsed",{}).get("equipment_type")
        if kind not in ("tank","pump","volume control tank") or e.get("confidence",0)<min_conf: continue
        x1,y1,x2,y2=e["box"]
        i=nearest_tag([d["box"] for d in dets],((x1+x2)/2,(y1+y2)/2))
        if i is not None: claims.setdefault(i,set()).add("pump" if kind=="pump" else "tank")
    return {i:next(iter(k)) if len(k)==1 else "conflict" for i,k in claims.items()}

def validate_coordinates(doc):
    w,h=doc["size"]
    errors=[]
    def check(v, label, box=False):
        if len(v)!=(4 if box else 2) or not all(math.isfinite(x) for x in v):
            errors.append(label+": invalid shape/nonfinite"); return
        if any(x<0 or x>lim for x,lim in zip(v,[w,h]*(len(v)//2))):
            errors.append(label+": outside image")
        if box and (v[0]>=v[2] or v[1]>=v[3]): errors.append(label+": degenerate box")
    for k in ("symbols","text"):
        for i,e in enumerate(doc[k]): check(e["box"],f"{k}[{i}]",True)
    for i,e in enumerate(doc["points"]): check(e["xy"],f"points[{i}]")
    for i,e in enumerate(doc["lines"]):
        for k in ("p1","p2"): check(e[k],f"lines[{i}].{k}")
    return errors

def iou(a,b):
    inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    area=lambda x:max(0,x[2]-x[0])*max(0,x[3]-x[1])
    return inter/max(area(a)+area(b)-inter,1e-12)

def evaluate(pred, gt, threshold=.5):
    result={}
    for cls in sorted({x["class"] for x in pred+gt}):
        p=sorted((x for x in pred if x["class"]==cls),key=lambda x:-x.get("score",0))
        g=[x for x in gt if x["class"]==cls]; used=set()
        for x in p:
            matches=[(iou(x["box"],y["box"]),i) for i,y in enumerate(g) if i not in used]
            if matches:
                v,i=max(matches)
                if v>=threshold: used.add(i)
        tp=len(used); fp=len(p)-tp; fn=len(g)-tp
        result[cls]={"tp":tp,"fp":fp,"fn":fn,"precision":tp/max(1,tp+fp),"recall":tp/max(1,tp+fn),"f1":2*tp/max(1,2*tp+fp+fn)}
    return result
