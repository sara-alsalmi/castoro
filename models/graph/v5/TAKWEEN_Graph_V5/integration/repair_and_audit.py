"""Kaggle postprocessing: predictions only for repair, GT only for evaluation."""
import json, math, sys, copy
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET
from integration_quality import iou,evaluate,validate_coordinates,nearest_tag
from evaluate_integration import read_gt

def center(b): return ((b[0]+b[2])/2,(b[1]+b[3])/2)
def repair(doc):
    out=copy.deepcopy(doc)
    syms=out["symbols"]
    scale=doc["pipeline"]["scale_xy"]
    boxes=[s["box"] for s in syms]
    claims={}
    for t in doc["text"]:
        kind=t.get("parsed",{}).get("equipment_type")
        if kind not in ("pump","tank","volume control tank") or t.get("confidence",0)<.90: continue
        idx=nearest_tag(boxes,center(t["box"]),radius=260/max(scale),margin=1.5)
        if idx is not None: claims.setdefault(idx,set()).add("tank" if kind=="volume control tank" else kind)
    for i,s in enumerate(syms):
        evidence=claims.get(i,set()); original=s["class_yolo"]
        if s["class"]=="pump" and original!="pump" and evidence!={"pump"}:
            s.update({"class":original,"class_source":"review:reverted_unconfirmed_pump","needs_review":True})
        if evidence=={"tank"} and original in ("general","instrumentation","tank"):
            s.update({"class":"tank","class_source":"review:unique_tank_tag","needs_review":True})
        if len(evidence)>1 or s["class"] in ("tank","pump"):
            s["needs_review"]=True
    return out

def tank_diagnostics(pred,gt):
    result=[]
    for g in gt:
        if g["class"]!="tank": continue
        ranked=sorted(pred,key=lambda p:-iou(p["box"],g["box"]))
        best=ranked[0] if ranked else None
        overlap=iou(best["box"],g["box"]) if best else 0
        reason=("correct" if best["class"]=="tank" else "classification") if overlap>=.5 else ("localization_or_missed" if overlap>0 else "missed")
        result.append({"gt_box":g["box"],"best_class":best["class"] if best else None,"best_iou":overlap,"best_box":best["box"] if best else None,"reason":reason})
    return result

def metrics(tp,fp,fn):
    return dict(tp=tp,fp=fp,fn=fn,precision=tp/max(1,tp+fp),recall=tp/max(1,tp+fn),f1=2*tp/max(1,2*tp+fp+fn))
def point_eval(pred, gt, tol):
    used=set()
    for p in sorted(pred,key=lambda x:-x.get("score",0)):
        candidates=[(math.dist(p["xy"],g["xy"]),i) for i,g in enumerate(gt) if i not in used and p["class"]==g["class"]]
        if candidates:
            d,i=min(candidates)
            if d<=tol: used.add(i)
    return metrics(len(used),len(pred)-len(used),len(gt)-len(used))

def graph_geometry(path):
    root=ET.parse(path).getroot()
    keys={e.get("id"):e.get("attr.name") for e in root.findall("{*}key")}
    nodes={}; labels=Counter(); points=[]; edges=[]
    for n in root.iterfind(".//{*}node"):
        d={keys.get(e.get("key")):e.text for e in n.findall("{*}data")}
        label=d.get("label","unknown"); labels[label]+=1
        try: xy=center([float(d[k]) for k in ("xmin","ymin","xmax","ymax")])
        except (KeyError,ValueError,TypeError): continue
        nodes[n.get("id")]=xy
        if label in ("connector","crossing"): points.append(dict(xy=xy,**{"class":label}))
    for e in root.iterfind(".//{*}edge"):
        d={keys.get(x.get("key")):x.text for x in e.findall("{*}data")}
        u,v=e.get("source"),e.get("target")
        if u in nodes and v in nodes and d.get("edge_label") in ("solid","non-solid"):
            edges.append({"p1":nodes[u],"p2":nodes[v],"type":d["edge_label"]})
    return labels,points,edges

def line_eval(pred,gt,w,h,tol):
    import cv2,numpy as np
    result={}
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*tol+1,2*tol+1))
    for kind in ("solid","non-solid"):
        a=np.zeros((h,w),np.uint8); b=a.copy()
        for segs,mask in ((pred,a),(gt,b)):
            for s in segs:
                if s["type"]==kind:
                    cv2.line(mask,tuple(round(x) for x in s["p1"]),tuple(round(x) for x in s["p2"]),1,1)
        if not b.any(): continue
        precision=float((a & cv2.dilate(b,kernel)).sum()/max(1,a.sum()))
        recall=float((b & cv2.dilate(a,kernel)).sum()/b.sum())
        result[kind]={"precision":precision,"recall":recall,"f1":2*precision*recall/max(1e-12,precision+recall)}
    return result

def main():
    base=Path("/kaggle/working/integration")
    gtpath=Path("/kaggle/input/datasets/saraalsalmi/pid2graph-patched/PID2Graph/Complete/PID2Graph OPEN100/7.graphml")
    doc=json.loads((base/"7.takween.json").read_text())
    candidate=repair(doc)
    gt=read_gt(gtpath)
    labels,points,edges=graph_geometry(gtpath)
    w,h=doc["size"]
    report={"tank_diagnostics":tank_diagnostics(doc["raw_yolo_symbols"],gt),
            "baseline":evaluate(doc["raw_yolo_symbols"],gt),
            "current":evaluate(doc["symbols"],gt),
            "candidate":evaluate(candidate["symbols"],gt),
            "coordinate_errors":validate_coordinates(candidate),
            "gt_node_labels":dict(labels),
            "point_metrics":{str(t):point_eval(doc["points"],points,t) for t in (5,10,20)} if points else None,
            "line_metrics_center_to_center_proxy":{str(t):line_eval(doc["lines"],edges,w,h,t) for t in (5,10,20)} if edges else None,
            "limitations":"GraphML edge center-to-center is a proxy, not exact pipe masks. Point metrics require matching explicit connector/crossing annotations. Candidate is not approved; GT only used for evaluation."}
    (base/"7.candidate.json").write_text(json.dumps(candidate,indent=2))
    (base/"7.audit.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
if __name__=="__main__": main()
