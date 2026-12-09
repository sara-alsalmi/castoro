import numpy as np
def vgg_crop(sheet, box, sx, sy):
    from PIL import Image
    import math
    x,y,r,b = [float(v)/s for v,s in zip(box,(sx,sy,sx,sy))]
    if not all(map(math.isfinite,(x,y,r,b))) or r<=x or b<=y:
        return None
    w,h=sheet.size
    if r<=0 or b<=0 or x>=w or y>=h:
        return None
    margin=max(4,round(.1*max(r-x,b-y)))
    crop=sheet.crop((max(0,math.floor(x)-margin),max(0,math.floor(y)-margin),
                     min(w,math.ceil(r)+margin),min(h,math.ceil(b)+margin))).convert("RGB")
    scale=224/max(crop.size)
    size=tuple(max(1,round(d*scale)) for d in crop.size)
    canvas=Image.new("RGB",(224,224),"white")
    canvas.paste(crop.resize(size,Image.Resampling.BILINEAR),
                 ((224-size[0])//2,(224-size[1])//2))
    return np.asarray(canvas,dtype=np.float32)

