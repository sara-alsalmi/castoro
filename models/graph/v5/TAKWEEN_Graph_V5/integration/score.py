import numpy as np, cv2
from PIL import Image
from geometry import raster
from repair_and_audit import graph_geometry,point_eval,metrics
from evaluate_integration import read_gt
from integration_quality import evaluate

def line_score(a,b,t):
    def hits(x,y):
        if not y.any():return 0
        d=cv2.distanceTransform((~y).astype('uint8'),cv2.DIST_L2,cv2.DIST_MASK_PRECISE)
        return int((x & (d<=t)).sum())
    return ratios(dict(pred_hits=hits(a,b),pred_pixels=int(a.sum()),gt_hits=hits(b,a),gt_pixels=int(b.sum())))
def ratios(d):
    p=d['pred_hits']/max(1,d['pred_pixels']);r=d['gt_hits']/max(1,d['gt_pixels'])
    return dict(d,precision=p,recall=r,f1=2*p*r/max(p+r,1e-12))
def score(gtpath,variants,before,after):
    gt=read_gt(gtpath)
    labels,pts,edges=graph_geometry(gtpath)
    w,h=before['size']
    if any(not (0<=x<r<=w and 0<=y<b<=h) for x,y,r,b in (s['box'] for s in gt)):raise ValueError('GT coordinate mismatch')
    report={}
    for name,syms in variants.items():
        m=evaluate(syms,gt)
        for k,v in m.items():report['symbols/'+name+'/'+k]=v
        report['symbols/'+name+'/micro']=metrics(*(sum(v[k] for v in m.values()) for k in ('tp','fp','fn')))
    for name,doc in [('before',before),('after',after)]:
        if pts:
            for t in (5,10,20):
                for k in ('all','connector','crossing'):
                    filt=lambda a:[p for p in a if k=='all' or p['class']==k]
                    report[f'points/{name}/{k}/{t}px']=point_eval(filt(doc['points']),filt(pts),t)
        for k in ('solid','non-solid'):
            path=gtpath.with_name(gtpath.stem+'.'+k+'.png')
            if path.exists():
                b=np.asarray(Image.open(path).convert('L'))>0
                if b.shape!=(h,w):raise ValueError('GT mask size mismatch')
                source='mask'
            else:
                b=raster(edges,(w,h),k)>0
                if not b.any():continue
                source='center_proxy'
            a=raster(doc['lines'],(w,h),k)>0
            for t in (5,10,20):report[f'lines/{source}/{name}/{k}/{t}px']=line_score(a,b,t)
    return report
def aggregate(reports):
    result={}
    for key in sorted(set().union(*(r.keys() for r in reports))):
        rows=[r[key] for r in reports if key in r]
        total=lambda k:sum(v[k] for v in rows)
        m=metrics(*(total(k) for k in ('tp','fp','fn'))) if 'tp' in rows[0] else ratios({k:total(k) for k in ('pred_hits','gt_hits','pred_pixels','gt_pixels')})
        result[key]=dict(m,sheets=len(rows),mean_sheet_f1=sum(v['f1'] for v in rows)/len(rows))
    return result
