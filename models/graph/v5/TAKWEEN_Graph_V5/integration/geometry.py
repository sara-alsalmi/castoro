import cv2, numpy as np, math
from skimage.morphology import skeletonize
from scipy.spatial import cKDTree

def raster(lines,size,kind):
    a=np.zeros(size[::-1],np.uint8)
    for s in lines:
        if s['type']==kind:
            cv2.line(a,tuple(map(round,s['p1'])),tuple(map(round,s['p2'])),1)
    return a

def trace(a,kind):
    # Visit each skeleton edge once. Suppress diagonal shortcuts around right angles.
    pixels=set(map(tuple,np.argwhere(a).tolist()))
    def neighbors(p):
        y,x=p
        return [(y+i,x+j) for i in (-1,0,1) for j in (-1,0,1)
                if (i or j) and (y+i,x+j) in pixels and
                not (i and j and ((y+i,x) in pixels or (y,x+j) in pixels))]
    adj={p:neighbors(p) for p in pixels}
    used=set()
    out=[]
    for p in sorted(adj,key=lambda p:(len(adj[p])==2,p)):
        for q in adj[p]:
            if (p,q) in used: continue
            path=[p]
            u,v=p,q
            while (u,v) not in used:
                used.update(((u,v),(v,u)))
                path.append(v)
                if len(adj[v])!=2: break
                u,v=v,next(z for z in adj[v] if z!=u)
            pts=cv2.approxPolyDP(np.array(path,np.int32),0.7,False).reshape(-1,2).tolist()
            out.extend(dict(type=kind,p1=i[::-1],p2=j[::-1]) for i,j in zip(pts,pts[1:]) if i!=j)
    return out

def clean(doc,mask=None):
    w,h=doc['size']
    if mask is not None and mask.shape!=(h,w): raise ValueError('Wrong mask size')
    lines=[]
    union=np.zeros((h,w),bool)
    for k,kind in enumerate(('solid','non-solid'),1):
        a=(mask==k) if mask is not None else raster(doc['lines'],(w,h),kind)>0
        # Remove isolated solid specks only. Never close gaps between parallel pipes.
        n,labels,stats,_=cv2.connectedComponentsWithStats(a.astype('uint8'))
        keep=stats[:,4]>=(3 if k==1 else 1)
        keep[0]=False
        sk=skeletonize(keep[labels])
        lines.extend(trace(sk,kind))
        union|=sk
    # Count distinct arms exiting a small ring around each skeleton pixel.
    a=np.pad(union,1)
    ring=np.stack([a[1+i:1+i+h,1+j:1+j+w] for i,j in
        [(-1,0),(-1,1),(0,1),(1,1),(1,0),(1,-1),(0,-1),(-1,-1)]])
    arms=(ring & ~np.roll(ring,1,axis=0)).sum(0)
    sites=np.argwhere(union & (arms>=3))[:,::-1]
    tree=cKDTree(sites) if len(sites) else None
    points=[]; review=[]
    for p in sorted(doc['points'],key=lambda p:-p.get('score',0)):
        xy=p['xy']
        ids=tree.query_ball_point(xy,6) if tree else []
        ids.sort(key=lambda i:math.dist(sites[i],xy))
        q=dict(p,original_xy=xy,needs_review=True,reason='no_clear_branch')
        if ids and not any(math.dist(sites[ids[0]],sites[i])>3 for i in ids):
            x,y=sites[ids[0]].tolist()
            count=int(arms[y,x])
            uncertain=count!=3 or p['class']!='connector' or p.get('score',0)<.7
            q.update(xy=[x,y],arms=count,needs_review=uncertain,
                     reason='verify_connectivity' if uncertain else 'three_arm_support')
        near=next((s for s in points if math.dist(q['xy'],s['xy'])<=2),None)
        if near is not None:
            if near['class']==q['class']:
                review.append(dict(q,needs_review=True,reason='possible_duplicate'))
                continue
            near.update(needs_review=True,reason='point_class_conflict')
            q.update(needs_review=True,reason='point_class_conflict')
        points.append(q)
    # Missing branches are suggestions only. Never infer connectivity from a cross.
    for xy in sites.tolist():
        if all(math.dist(xy,p['xy'])>6 for p in points+review):
            review.append(dict(xy=xy,reason='unclassified_branch',needs_review=True))
    return lines,points,review
