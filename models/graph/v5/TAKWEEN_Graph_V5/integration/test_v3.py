import unittest,tempfile,sys,types,json,csv
from unittest.mock import patch
from pathlib import Path
import numpy as np
from PIL import Image
from cascade import decide,mapping,tags
from geometry import clean
from run import split,main
from crop import vgg_crop
from score import aggregate

def seg(a,b,k='solid'):return dict(p1=a,p2=b,type=k)
def sym(k='general',score=.4):return {'class':k,'box':[10,10,30,30],'score':score}
def vote(k):return dict(sym(),vgg16=dict(label=k,confidence=.99,margin=.98))
class Tests(unittest.TestCase):
 def test_crop(self):
    im=Image.new('RGB',(120,120),'black')
    for box in ([0,0,100,30],[0,0,30,100],[100,100,120,120]):
        a=vgg_crop(im,box,1,1)
        self.assertEqual(a.shape,(224,224,3))
        self.assertTrue(np.array_equal(a,vgg_crop(im,[v*2 for v in box],2,2)))
        if box[0]==0:self.assertEqual(a[0,0,0],255)
 def test_routes(self):
    self.assertTrue(decide(vote('background'),set(),[],True)['quarantine'])
    self.assertEqual(decide(vote('pump'),set(),[],True)['class'],'general')
    lines=[seg([0,20],[10,20]),seg([30,20],[50,20])]
    self.assertEqual(decide(vote('pump'),{'pump'},lines,True)['class'],'pump')
    self.assertFalse(decide(sym('arrow',.99),set(),[],True)['needs_review'])
    self.assertTrue(decide(vote('crossing'),set(),[],True)['needs_review'])
 def test_overlap(self):
    lines=[seg([1,10],[22,10]),seg([30,10],[11,10]),seg([1,12],[30,12]),seg([1,10],[30,10],'non-solid')]
    out,_,_=clean(dict(size=[40,40],lines=lines,points=[]))
    self.assertEqual(len(out),3)
 def test_branch(self):
    d=dict(size=[40,40],lines=[seg([1,20],[39,20]),seg([20,1],[20,20])],points=[dict(xy=[22,20],score=.9,**{'class':'connector'})])
    self.assertEqual(clean(d)[1][0]['xy'],[20,20])
    d['lines'].append(seg([20,20],[20,39]))
    self.assertTrue(clean(d)[1][0]['needs_review'])
 def test_overlap_guard(self):
    with tempfile.TemporaryDirectory() as td:
        p=Path(td)/'manifest'
        p.write_text(json.dumps(dict.fromkeys(['yolo','unet','vgg16','development'],[dict(family='A',sha256='a'*64)])))
        with self.assertRaises(ValueError):split([dict(image=p,family='a',sha256='b'*64)],p)
        self.assertIn('held_out',split([dict(image=p,family='B',sha256='b'*64)],p))
 def test_mask_crossing_and_loop(self):
    from geometry import raster
    mask=np.zeros((45,45),np.uint8)
    mask[10:31,10]=mask[10:31,30]=mask[10,10:31]=mask[30,10:31]=1
    mask[20,5:35]=2
    lines,_,_=clean(dict(size=[45,45],lines=[],points=[]),mask)
    for k in ('solid','non-solid'):self.assertTrue(raster(lines,(45,45),k).any())
 def test_real_mask_metric(self):
    from score import line_score
    a=np.eye(20,dtype=bool)
    self.assertEqual(line_score(a,a,0)['f1'],1)
    self.assertEqual(line_score(a,a&False,0)['f1'],0)
 def test_map(self):
    with tempfile.TemporaryDirectory() as td:
        p=Path(td)/'mapping.json'
        names='valve arrow background connector crossing general inlet/outlet instrumentation pump tank'.split()
        p.write_text(json.dumps({'idx_to_class':dict(enumerate(names))}))
        self.assertEqual(mapping(p),names)
 def test_end_to_end(self):
    with tempfile.TemporaryDirectory() as td:
        p=Path(td);im=p/'x.png';Image.new('RGB',(60,60),'white').save(im)
        labels='arrow background connector crossing general inlet/outlet instrumentation pump tank valve'.split()
        (p/'map').write_text(json.dumps(dict(zip(labels,range(10)))))
        (p/'base').write_text(json.dumps(dict(image='x.png',size=[60,60],pipeline=dict(scale_xy=[1,1]),raw_yolo_symbols=[sym()],symbols=[sym()],lines=[],points=[],text=[])))
        (p/'s').write_text(f'image,cached,multiscale\n{im},{p}/base,{p}/base\n')
        keys=['label','xmin','ymin','xmax','ymax']
        im.with_suffix('.graphml').write_text('<graphml>'+''.join(f'<key id="{k}" attr.name="{k}"/>' for k in keys)+'<graph><node id="n">'+''.join(f'<data key="{k}">{v}</data>' for k,v in zip(keys,['general',10,10,30,30]))+'</node></graph></graphml>')
        fake=types.SimpleNamespace
        model=fake(predict=lambda x,verbose:np.eye(10)[[4]])
        tf=fake(keras=fake(models=fake(load_model=lambda *a,**kw:model),backend=fake(clear_session=lambda:None)))
        with patch.dict(sys.modules,{'tensorflow':tf,'tensorflow.keras.applications.vgg16':fake(preprocess_input=lambda x:x)}),patch.object(sys,'argv',['run','--sheets',str(p/'s'),'--out',str(p),'--mapping',str(p/'map'),'--vgg','v','--yolo','y','--unet','u']):
            main()
        self.assertEqual(json.loads(next(p.rglob('summary.json')).read_text())['symbols/full/micro']['f1'],1)
if __name__=='__main__':unittest.main()
