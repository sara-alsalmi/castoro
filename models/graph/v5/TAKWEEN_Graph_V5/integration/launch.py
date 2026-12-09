"""Kaggle runner. Set TAKWEEN_SHEETS and TAKWEEN_EXPOSURE for separate evaluation."""
from pathlib import Path
import os,sys,subprocess,zipfile,shutil,time,csv,json
from datetime import datetime
root=Path(__file__).resolve().parent
work=Path('/kaggle/working')
inp=Path('/kaggle/input')
def locate(env,name,optional=False):
    if os.getenv(env):return Path(os.environ[env])
    paths=list(work.rglob(name))+list(inp.rglob(name))
    if len(paths)>1:raise ValueError(f'Set {env} to select one of {paths}')
    if paths:return paths[0]
    if not optional:raise FileNotFoundError(name+' missing. Attach weights or set '+env)
def main():
    out=work/('takween_results_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    out.mkdir()
    custom=os.getenv('TAKWEEN_SHEETS')
    if custom:sheets=Path(custom)
    else:
        im=next(inp.rglob('Complete/PID2Graph OPEN100/7.png'))
        old=work/'integration/7.takween.json'
        multi=work/'integration/7.multiscale.json'
        fresh=os.getenv('TAKWEEN_FRESH')=='1'
        sheets=out/'sheets.csv'
        with sheets.open('w',newline='') as f:
            writer=csv.writer(f);writer.writerow(['image','family','cached','multiscale'])
            writer.writerow([im,'OPEN100',old if old.exists() and not fresh else '',multi if multi.exists() and not fresh else ''])
    archive=locate('TAKWEEN_ZIP','VGG16_final_results.zip',True)
    mapping=Path(os.environ['TAKWEEN_MAPPING']) if os.getenv('TAKWEEN_MAPPING') else archive or locate('TAKWEEN_MAPPING','class_mapping.json')
    model=locate('TAKWEEN_VGG','best_vgg16.keras',True)
    if not model and archive:
        with zipfile.ZipFile(archive) as z:
            names=[n for n in z.namelist() if n.endswith('.keras') and '__MACOSX' not in n]
            if len(names)!=1:raise ValueError('Attach best_vgg16.keras or set TAKWEEN_VGG')
            model=root/'extracted_model.keras'
            with z.open(names[0]) as src,model.open('wb') as dst:shutil.copyfileobj(src,dst)
    if not model:raise FileNotFoundError('Attach best_vgg16.keras from VGG16/')
    y=work/'m1/vision/weights/yolo_final_all9.pt'
    u=work/'unet/vision/weights/structure_unet_v3_all12.pt'
    if not y.exists():y=locate('TAKWEEN_YOLO',y.name,True) or y
    if not u.exists():u=locate('TAKWEEN_UNET',u.name,True) or u
    args=[sys.executable,str(root/'run.py'),'--sheets',str(sheets),'--out',str(out),'--yolo',os.getenv('TAKWEEN_YOLO',str(y)),'--unet',os.getenv('TAKWEEN_UNET',str(u)),'--vgg',str(model),'--mapping',str(mapping)]
    if os.getenv('TAKWEEN_EXPOSURE'):args+=['--exposure',os.environ['TAKWEEN_EXPOSURE']]
    subprocess.run(args,check=True,env=dict(os.environ,TF_FORCE_GPU_ALLOW_GROWTH='true'))
    print(shutil.make_archive(str(out),'zip',out))
if __name__=='__main__':main()
