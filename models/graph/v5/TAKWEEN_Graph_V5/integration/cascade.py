import json,zipfile,copy,math
from pathlib import Path
import numpy as np
from crop import vgg_crop
from integration_quality import nearest_tag,iou

CLASSES=set('arrow background connector crossing general inlet/outlet instrumentation pump tank valve'.split())
ALWAYS={'tank','pump','valve','general'}
def mapping(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names=[n for n in z.namelist() if Path(n).name=='class_mapping.json' and '__MACOSX' not in n]
            if len(names)!=1: raise ValueError('Need exactly one class_mapping.json')
            d=json.loads(z.read(names[0]))
    else: d=json.loads(Path(path).read_text())
    def find(d):
        if isinstance(d,list) and len(d)==10 and all(isinstance(x,str) for x in d) and set(d)==CLASSES:return d
        if isinstance(d,dict):
            if set(d)==CLASSES and set(map(str,d.values()))==set(map(str,range(10))):return sorted(d,key=lambda k:int(d[k]))
            if set(d)==set(map(str,range(10))):return find([d[str(i)] for i in range(10)])
            for v in d.values():
                r=find(v)
                if r:return r
    labels=find(d)
    if not labels: raise ValueError('Unrecognized VGG16 class mapping. Do not guess the order.')
    return labels

def tags(doc,syms):
    boxes=[s['box'] for s in syms]
    claims=[set() for _ in boxes]
    for t in doc['text']:
        k=t.get('parsed',{}).get('equipment_type')
        if k=='volume control tank': k='tank'
        if t.get('category')=='instrument_tag': k='instrumentation'
        if k not in ('tank','pump','instrumentation') or t.get('confidence',0)<.9:continue
        x,y,r,b=t['box']
        i=nearest_tag(boxes,((x+r)/2,(y+b)/2),260/max(doc['pipeline']['scale_xy']),1.5)
        if i is not None:claims[i].add(k)
    return claims

def ports(box,lines):
    x,y,r,b=box
    sides=set()
    for l in lines:
        for u,v in (l['p1'],l['p2']):
            if x-4<=u<=r+4 and y-4<=v<=b+4:
                dist=[abs(u-x),abs(u-r),abs(v-y),abs(v-b)]
                if min(dist)<=4:sides.add((l['type'],dist.index(min(dist))))
    return len([s for s in sides if s[0]=='solid']),any(s[0]=='non-solid' for s in sides)

def predict(sheet,syms,model,labels,claims):
    from tensorflow.keras.applications.vgg16 import preprocess_input
    selected=[i for i,s in enumerate(syms) if s['score']<.85 or s['class'] in ALWAYS or claims[i]-{s['class']}]
    for start in range(0,len(selected),32):
        ids=selected[start:start+32]
        crops=[vgg_crop(sheet,syms[i]['box'],1,1) for i in ids]
        if any(c is None for c in crops):raise ValueError('Invalid crop')
        probs=np.asarray(model.predict(preprocess_input(np.stack(crops)),verbose=0))
        if probs.shape!=(len(ids),10) or not np.isfinite(probs).all() or np.min(probs)<0 or not np.allclose(probs.sum(1),1,atol=.001):raise ValueError('Expected 10 softmax probabilities')
        for i,p in zip(ids,probs):
            a,b=np.argsort(p)[-2:]
            syms[i]['vgg16']=dict(label=labels[b],confidence=float(p[b]),margin=float(p[b]-p[a]),probabilities=dict(zip(labels,map(float,p))))

def decide(s,claims,lines,full):
    c=s['class']; v=s.get('vgg16'); low=s['score']<.30
    n,signal=ports(s['box'],lines) if full else (0,False)
    q=dict(s,class_yolo=c,class_source='yolo',needs_review=False,reason='high_yolo')
    if full:q.update(tags=sorted(claims),solid_sides=n,signal_nearby=signal)
    def finish(reason,review=True,label=None):
        q.update(reason=reason,needs_review=review)
        if label:q.update({'class':label,'class_source':'vgg16_context' if full else 'vgg16'})
        return q
    if not v:return q
    k=v['label']
    strong=v['confidence']>=.90 and v['margin']>=.20
    if not strong:return finish('weak_vgg')
    if k in {'background','connector','crossing'}:
        if k=='background' and v['confidence']>=.98 and s['score']<.55 and not (full and (claims or n or signal)):
            q['quarantine']=True
        return finish('check_'+k)
    if full and (len(claims)>1 or claims-{k}):return finish('tag_conflict')
    supported=claims=={k} and (k!='pump' or (n>=2 and not signal))
    if k==c:
        return finish('agreement',bool((low and not (full and supported)) or (full and k=='pump' and signal)))
    if full and supported:return finish('tag_and_vgg',True,k)
    if not low and s['score']<.55 and v['confidence']>=.98 and (not full or (k not in ('pump','tank') and c not in ('pump','tank') and n>=1)):
        return finish('provisional_relabel',True,k)
    return finish('unresolved_disagreement')

def resolve(syms,doc,lines,full):
    claims=tags(doc,syms) if full else [set() for s in syms]
    kept=[]; review=[]
    for s,t in sorted(zip(syms,claims),key=lambda pair:-pair[0]['score']):
        q=decide(s,t,lines,full)
        if q.get('quarantine'):review.append(q);continue
        duplicate=False
        for old in kept:
            if iou(old['box'],q['box'])<.70:continue
            if old['class']==q['class']:
                review.append(dict(q,reason='duplicate',needs_review=True));duplicate=True;break
            for item in (old,q):item.update(needs_review=True,reason='overlapping_classes')
        if not duplicate:kept.append(q)
    return kept,review
