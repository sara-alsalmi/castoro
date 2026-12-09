import argparse,os,sys,json,subprocess,hashlib,csv
from pathlib import Path
import numpy as np
from PIL import Image
from cascade import mapping,tags,predict,resolve
from geometry import clean
from multi import detect,merge_tanks
from integration_quality import validate_coordinates
from score import score,aggregate
ROOT=Path(__file__).resolve().parent
def save(p,d):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(d,indent=1,allow_nan=False))
    tmp.replace(p)
def digest(image):
    return hashlib.sha256((str(image.size)).encode()+image.convert('RGB').tobytes()).hexdigest()
def split(rows,exposure):
    if not exposure:return 'development_unverified'
    data=json.loads(Path(exposure).read_text())
    blocked=set()
    for k in ('yolo','unet','vgg16','development'):
        items=data.get(k)
        if not items or any(not all(r.get(f) for f in ('family','sha256')) or len(r['sha256'])!=64 for r in items):
            raise ValueError('Incomplete exposure manifest: '+k)
        blocked.update(v.strip().lower() for r in items for v in (r['family'],r['sha256']))
    for r in rows:
        if not r.get('family') or r['family'].strip().lower() in blocked or r['sha256'] in blocked or r['image'].as_posix().lower().endswith('/pid2graph open100/7.png'):
            raise ValueError('Missing family or overlap with training/development: '+str(r['image']))
    return 'held_out_against_supplied_manifest'
def main():
    p=argparse.ArgumentParser()
    for k in ['sheets','out','yolo','unet','vgg','mapping']:p.add_argument('--'+k,required=True,type=Path)
    p.add_argument('--exposure',type=Path)
    a=p.parse_args()
    labels=mapping(a.mapping)
    with a.sheets.open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
    if not rows:raise ValueError('No sheets')
    for r in rows:
        im=r['image']=Path(r['image']).resolve()
        with Image.open(im) as img:r['sha256']=digest(img)
        if not im.with_suffix('.graphml').exists():raise FileNotFoundError(im.with_suffix('.graphml'))
    if len(set(r['sha256'] for r in rows))!=len(rows):raise ValueError('Duplicate sheet pixels')
    group=split(rows,a.exposure)
    out=a.out/group
    out.mkdir(parents=True,exist_ok=False)
    save(out/'settings.json',dict(args={k:str(v) for k,v in vars(a).items()},labels=labels,group=group,sheets=[dict(r,image=str(r['image'])) for r in rows]))
    reports=[]
    for r in rows:
        im=r['image'];dest=out/(im.stem+'_'+r['sha256'][:10]);dest.mkdir()
        base=r.get('cached','').strip()
        if base and a.exposure:raise ValueError('Use fresh inference for held-out evaluation')
        if not base:
            subprocess.run([sys.executable,str(ROOT/'takween_pipeline.py'),'--image',str(im),'--out',str(dest),'--yolo',str(a.yolo),'--unet',str(a.unet)],check=True,env=dict(os.environ,FLAGS_use_mkldnn='0'))
            base=dest/(im.stem+'.takween.json')
        doc=json.loads(Path(base).read_text())
        sheet=Image.open(im).convert('RGB')
        if list(sheet.size)!=doc['size'] or doc['image']!=im.name or validate_coordinates(doc):raise ValueError('Invalid or mismatched cached output')
        mp=Path(base).with_name(im.stem+'.mask.npy')
        lines,points,extra=clean(doc,np.load(mp) if mp.exists() else None)
        raw=doc['raw_yolo_symbols']
        cached_multi=r.get('multiscale','').strip()
        if cached_multi and a.exposure:raise ValueError('Fresh multiscale inference required')
        if cached_multi:
            md=json.loads(Path(cached_multi).read_text())
            if md['size']!=doc['size'] or md['image']!=im.name:raise ValueError('Wrong multiscale sheet')
            tanks=[dict(s,**{'class':'tank'}) for s in md['symbols'] if s['class']=='tank']
        else:tanks=merge_tanks([s for s in raw if s['class']=='tank'],detect(im,a.yolo))
        expanded=[s for s in raw if s['class']!='tank']+tanks
        def plain(items):return [{k:s[k] for k in ('class','score','box')} for s in items]
        standard=plain(raw);multi=plain(expanded)
        import tensorflow as tf
        model=tf.keras.models.load_model(a.vgg,compile=False)
        predict(sheet,standard,model,labels,[set() for s in standard])
        predict(sheet,multi,model,labels,tags(doc,multi))
        del model
        tf.keras.backend.clear_session()
        vgg,_=resolve(standard,doc,[],False)
        final,removed=resolve(multi,doc,lines,True)
        result=dict(doc,symbols=final,lines=lines,points=points,model='YOLO multiscale + VGG16 + OCR/NLP + U-Net',pump_fix={'enabled':False,'replaced_by':'cascade'},pipeline=dict(doc['pipeline'],vgg16='cascade',geometry='mask' if mp.exists() else 'cached_segments',ground_truth_used=False))
        errors=validate_coordinates(result)
        if errors:raise ValueError(errors)
        result['coordinate_validation']=dict(passed=True,errors=[])
        review=dict(symbols=[s for s in final if s['needs_review']],quarantined=removed,points=[s for s in points if s['needs_review']],spatial_candidates=extra)
        variants=dict(yolo=raw,previous=doc['symbols'],yolo_vgg=vgg,multiscale=plain(expanded),full=final)
        save(dest/'variants.json',variants)
        save(dest/'final.takween.json',result)
        save(dest/'review.json',review)
        # References are opened only after all candidate predictions are written.
        report=score(im.with_suffix('.graphml'),variants,doc,result)
        save(dest/'metrics.json',report)
        reports.append(report)
        print(im, 'review counts', {k:len(v) for k,v in review.items()},flush=True)
        print({k:round(v['f1'],4) for k,v in report.items() if k.endswith(('/micro','/tank','/pump','/10px'))})
    summary=aggregate(reports)
    save(out/'summary.json',summary)
    with (out/'comparison.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['metric']+sorted(set().union(*(v.keys() for v in summary.values()))))
        writer.writeheader()
        for k,v in summary.items():writer.writerow(dict(metric=k,**v))
    print('Finished',group,len(rows),out)
if __name__=='__main__':main()
