#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Render NOVA's original visual identity. Optional audio input must be owned.

The generated media are reviewed and checked separately before distribution.
Requires Pillow and ffmpeg on the artwork build machine, not on the console.
"""
import argparse
import math
import random
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W,H=1280,720
FONT="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
REG="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
CYAN=(75,211,255)
VIOLET=(186,76,255)
WHITE=(239,249,255)
random.seed(27)
STARS=[(random.randrange(W),random.randrange(H),random.choice([1,1,1,2]),random.random()) for _ in range(110)]

def font(size,bold=True):
    return ImageFont.truetype(FONT if bold else REG,size)

def mark(size, angle=0, opacity=1):
    im=Image.new("RGBA",(size,size))
    d=ImageDraw.Draw(im)
    c=size/2
    r=size*.32
    alpha=int(255*opacity)
    d.ellipse((c-r,c-r,c+r,c+r),outline=(*CYAN,alpha),width=max(2,int(size*.016)))
    for k,color in enumerate((WHITE,CYAN,VIOLET,VIOLET)):
        a=angle+k*math.pi/4
        reach=size*(.39 if k<2 else .33)
        dx,dy=math.cos(a)*reach,math.sin(a)*reach
        d.line((c-dx,c-dy,c+dx,c+dy),fill=(*color,alpha),width=max(2,int(size*.015)))
    d.ellipse((c-size*.018,c-size*.018,c+size*.018,c+size*.018),fill=(*WHITE,alpha))
    blur=im.filter(ImageFilter.GaussianBlur(size*.02))
    blur.alpha_composite(im)
    return blur

def centered(draw, text, y, f, fill, width=W):
    draw.text((width/2,y),text,font=f,fill=fill,anchor="mt")

def logo(path):
    im=Image.new("RGBA",(512,512))
    im.alpha_composite(mark(360),(76,-2))
    d=ImageDraw.Draw(im)
    centered(d,"NOVA",350,font(76),WHITE,512)
    centered(d,"P S X",435,font(33,False),CYAN,512)
    im.save(path)

def background():
    im=Image.new("RGB",(W,H))
    d=ImageDraw.Draw(im)
    for y in range(H):
        a=1-abs(y-H*.43)/(H*.6)
        d.line((0,y,W,y),fill=(int(5+3*a),int(10+14*a),int(24+27*a)))
    return im

BG=background()
TITLE=font(78)
SUB=font(22,False)
def frame(t,duration,mode):
    im=BG.copy().convert("RGBA")
    d=ImageDraw.Draw(im)
    for x,y,r,phase in STARS:
        a=.45+.35*math.sin(1.7*t+phase*6)
        shade=int(85+120*a)
        d.ellipse((x,y,x+r,y+r),fill=(int(shade*.65),int(shade*.85),shade,255))
    # Thin, restrained orbit lines behind the mark.
    for i in range(2):
        color=(*((27,68,122) if i==0 else (36,46,99)),255)
        d.ellipse((W/2-420-i*35,H/2-190-i*18,W/2+420+i*35,H/2+190+i*18),outline=color,width=1)
    elapsed=min(1,t/1.1)
    ease=1-(1-elapsed)**3
    scale=int(285+40*ease)
    # End on a fixed Nova mark; no imitation of any console startup logo.
    icon=mark(scale,(1-ease)*(-math.pi*.55),min(1,t/.5))
    im.alpha_composite(icon,(int(W/2-scale/2),int(245-scale/2)))
    overlay=Image.new("RGBA",(W,H))
    d=ImageDraw.Draw(overlay)
    opacity=int(255*min(1,max(0,(t-.45)/.65)))
    centered(d,"NOVApsx",425,TITLE,(*WHITE,opacity))
    centered(d,"P S 1   C O N S O L E" if mode=="boot" else "G A M E   S T A R T",520,SUB,(*CYAN,opacity))
    im.alpha_composite(overlay)
    if t>duration-.45:
        f=(duration-t)/.45
        im=Image.blend(Image.new("RGBA",(W,H),(4,7,18,255)),im,max(0,f))
    return im.convert("RGB")

def render(path,mode,duration,audio=None):
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r","24","-i","pipe:0"]
    if audio:
        cmd+=["-i",str(audio),"-af",f"volume=0.78,afade=t=out:st={duration-.4}:d=0.4","-c:a","aac","-b:a","96k","-ar","48000"]
    else:
        cmd+=["-an"]
    cmd+=["-t",str(duration),"-c:v","libx264","-preset","fast","-crf","23","-pix_fmt","yuv420p","-movflags","+faststart",str(path)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as p:
        for i in range(round(24*duration)):
            p.stdin.write(frame(i/24,duration,mode).tobytes())
        p.stdin.close()
        if p.wait()!=0: raise RuntimeError("ffmpeg failed")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--startup",type=Path)
    parser.add_argument("--menu",type=Path)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    logo(args.out/"novapsx_logo.png")
    render(args.out/"intro.mp4","boot",4.5,args.startup)
    render(args.out/"game_intro.mp4","game",3.0,args.startup)
    if args.menu:
        subprocess.run(["ffmpeg","-v","error","-y","-i",str(args.menu),"-af","volume=0.60,afade=t=in:d=0.25,afade=t=out:st=23.65:d=0.35","-c:a","libmp3lame","-b:a","96k",str(args.out/"menu_music.mp3")],check=True)
if __name__=="__main__": main()
