"""Build exposure.json from a complete CSV of known prior drawings."""
import csv,json,sys
from PIL import Image
from run import digest
from pathlib import Path
def build(source,target):
    data={k:[] for k in ('yolo','unet','vgg16','development')}
    with open(source,encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            with Image.open(row['image']) as im:
                data[row['group']].append(dict(family=row['family'],sha256=digest(im)))
    if not all(data.values()):raise ValueError('Include all three model groups and development')
    Path(target).write_text(json.dumps(data,indent=2))
if __name__=='__main__':build(*sys.argv[1:])
