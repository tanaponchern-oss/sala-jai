#!/usr/bin/env python3
"""Run inside a folder with orig/*.png (sticker art with a word under it): writes <pose>.png,
the character only, transparent, with a clean white outline."""
import glob, os
import numpy as np
from PIL import Image
from scipy import ndimage as nd
for f in sorted(glob.glob("orig/*.png")):
    im=Image.open(f); mode=im.mode; a=np.array(im.convert("RGBA")).astype(float); rgb,al=a[...,:3],a[...,3]
    if al.min()<250: rgb=rgb*(al[...,None]/255)+255*(1-al[...,None]/255)
    mx,mn=rgb.max(2),rgb.min(2)
    pale=(mn>185)&(mx-mn<22)
    lab,n=nd.label(pale); edge=set(lab[0])|set(lab[-1])|set(lab[:,0])|set(lab[:,-1]); edge.discard(0)
    fg=~np.isin(lab,list(edge)); fg=nd.binary_opening(fg,iterations=2)
    lab,n=nd.label(fg); sizes=nd.sum(fg,lab,range(1,n+1)); box=nd.find_objects(lab); keep=np.zeros_like(fg); info=[]
    for i,(s,b) in enumerate(zip(sizes,box),1):
        info.append((int(s),b[0].start,b[0].stop,b[1].start,b[1].stop))
        if s>900 and b[0].start<830 and b[0].stop<940: keep|=lab==i
    keep=nd.binary_fill_holes(keep)
    d=nd.distance_transform_edt(~keep); soft=np.clip(1-(d-0.0),0,1)      # 1 px feather
    ring=np.clip(15-d,0,1)
    out=np.zeros(a.shape); m=soft[...,None]
    out[...,:3]=rgb*keep[...,None]+255*(~keep[...,None]); out[...,3]=255*ring
    ys,xs=np.where(ring>0); o=Image.fromarray(out.astype("uint8"),"RGBA").crop((xs.min(),ys.min(),xs.max()+1,ys.max()+1))
    p=os.path.basename(f); o.save(p); print(p,mode,im.size,"->",o.size,(int(xs.min()),int(ys.min())),sorted(info,reverse=True)[:7])
