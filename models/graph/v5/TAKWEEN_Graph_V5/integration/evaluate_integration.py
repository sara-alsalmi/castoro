"""Evaluate fixed output vs raw YOLO on a matching full-sheet GraphML."""
import argparse,json,xml.etree.ElementTree as ET
from integration_quality import evaluate,validate_coordinates

def read_gt(path):
    root=ET.parse(path).getroot()
    keys={e.get("id"):e.get("attr.name") for e in root.findall("{*}key")}
    out=[]
    for n in root.iterfind(".//{*}node"):
        d={keys.get(e.get("key")):e.text for e in n.findall("{*}data")}
        if d.get("label") in {"valve","pump","tank","instrumentation","general","arrow","inlet/outlet"}:
            out.append({"class":d["label"],"box":[float(d[k]) for k in ("xmin","ymin","xmax","ymax")]})
    if not out: raise ValueError("No labeled boxes in ground truth")
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--prediction",required=True);p.add_argument("--ground-truth",required=True)
    p.add_argument("--output",required=True);a=p.parse_args()
    d=json.load(open(a.prediction)); gt=read_gt(a.ground_truth)
    errors=validate_coordinates(d)
    w,h=d["size"]
    if any(not (0<=x1<x2<=w and 0<=y1<y2<=h) for x1,y1,x2,y2 in (g["box"] for g in gt)):
        raise ValueError("Ground truth not in original sheet coordinate frame")
    if errors: raise ValueError(errors)
    baseline=d.get("raw_yolo_symbols")
    if baseline is None: raise ValueError("Missing raw YOLO baseline")
    result={"iou_threshold":.5,"ground_truth_count":len(gt),"coordinates_passed":True,
            "before":evaluate(baseline,gt),"after":evaluate(d["symbols"],gt)}
    with open(a.output,"w") as f: json.dump(result,f,indent=2)
    print(json.dumps(result,indent=2))
