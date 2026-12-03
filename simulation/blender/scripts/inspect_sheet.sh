#!/bin/sh
# usage: inspect_sheet.sh <asset> <out_png>   (Workbench 4-view sheet of the CAD meshes)
A="$1"; OUT="$2"; T="$(dirname "$OUT")/_inspect_$A"
"/c/Program Files/Blender Foundation/Blender 5.3/blender.exe" -b --factory-startup -P simulation/blender/scripts/inspect_cad.py -- "simulation/cad/out/$A" "$T" >/dev/null 2>&1
simulation/.venv-cad/Scripts/python.exe -c "
import sys
from PIL import Image
d, out = sys.argv[1], sys.argv[2]
ims=[Image.open(f'{d}/inspect_{n}.png').convert('RGB') for n in ('front','side','top','iso')]
w,h=ims[0].size; s=Image.new('RGB',(2*w,2*h))
for i,im in enumerate(ims): s.paste(im,((i%2)*w,(i//2)*h))
s.resize((w,h)).save(out)" "$T" "$OUT"
