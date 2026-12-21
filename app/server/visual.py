"""Bildbasierte Zusatzmessungen. Keine Vorlagen oder externen Modelle nötig."""
from statistics import median
import cv2 as cv
import numpy as np


def blobs(mask, width=1, height=1):
    kernel = cv.getStructuringElement(cv.MORPH_RECT, (width, height))
    merged = cv.morphologyEx(mask.astype(np.uint8), cv.MORPH_CLOSE, kernel)
    return cv.connectedComponentsWithStats(merged)[2][1:].tolist()


def inside(box, x, y):
    a, b, w, h = box[:4]
    return a <= x < a+w and b <= y < b+h


def hit(box, words):
    return [w for w in words if inside(box, w["x"]+w["w"]/2, w["y"]+w["h"]/2)]


def square_lattice(edge):
    """Zwei ähnlich grosse quadratische Konturen liefern den Rasterabstand.
    Weitere Zellen benötigen eigene sichtbare Kanten an mindestens drei Seiten."""
    height, width = edge.shape
    minimum = max(32, min(height, width)*.055)
    contours, _ = cv.findContours(np.uint8(edge > 7), cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
    seeds = []
    for c in contours:
        x, y, w, h = cv.boundingRect(c)
        if minimum < w < min(height, width)*.37 and .94 < h/w < 1.06 and cv.contourArea(c) > w*h*.8:
            seeds.append((x+w/2, y+h/2, (w+h)/2))
    best = []
    seen = set()
    for x, y, size in seeds[:80]:
        for ax, ay, other in seeds[:80]:
            dx, dy = abs(ax-x), abs(ay-y)
            pitch = max(dx, dy)
            if min(dx, dy) > size*.04 or abs(other-size) > size*.08 or not size < pitch < size*1.52:
                continue
            key = tuple(round(v/6) for v in (x % pitch, y % pitch, pitch))
            if key in seen:
                continue
            seen.add(key)
            side = median([s for _, _, s in seeds if abs(size-s)<size*.08])
            cells = []
            for cy in np.arange(y % pitch, height, pitch):
                for cx in np.arange(x % pitch, width, pitch):
                    if min(cx, cy, width-cx, height-cy) < side*.52:
                        continue
                    x0, y0 = round(cx), round(cy)
                    span, pad = round(side*.31), max(2, round(side*.025))

                    def sides(r):
                        return [float((a>9).mean()) for d in (-r, r) for a in
                                (edge[y0+d-pad:y0+d+pad+1, x0-span:x0+span],
                                 edge[y0-span:y0+span, x0+d-pad:x0+d+pad+1])]

                    normal = sides(round(side/2))
                    # Scharfe, durchlaufende 1-px-Kanten belegen nur zwei Abtastzeilen.
                    thin=min(normal)>=1.95/(2*pad+1)
                    if not thin and (sorted(normal)[1] < .28 or sum(normal)<1.65):
                        continue
                    # Vergrösserte, hervorgehobene Karten anhand des äusseren Rahmens.
                    extent = side
                    if min(cx,cy,width-cx,height-cy) > pitch*.56 and min(sides(round(pitch/2))) > .6:
                        extent = pitch
                    cells.append((x0, y0, extent))
            connected=[c for c in cells if any(abs(c[0]-a)<pitch*.16 and abs(c[1]-b)<pitch*.16 for a,b,_ in seeds)]
            for _ in range(len(cells)):
                more=[c for c in cells if c not in connected and any(abs(c[0]-a)+abs(c[1]-b)<pitch*1.1 for a,b,_ in connected)]
                if not more:
                    break
                connected.extend(more)
            if len(connected) > len(best):
                best = connected
            if len(seen) >= 16:
                break
        if len(seen) >= 16:
            break
    return best if len(best) >= 4 else []


def read_details(image, items, reader):
    """Kleine Schrift auf getrennten, vergrösserten Zeilen erneut lesen."""
    from PIL import Image
    import re
    from collections import Counter
    candidates = [b for b in items if b["kind"]=="text" or
                  (b["tentative"] and b["kind"]=="image")]
    if not candidates:
        return
    height=72
    page=np.full((min(len(candidates),40)*height,2400),255,np.uint8)
    for i,b in enumerate(candidates[:40]):
        x,y,w,h=[b[k] for k in ("x","y","w","h")]
        patch=image[y:y+h,x:x+w]
        target=(max(4,min(550,round(49*w/h))),49)
        large=cv.resize(patch,target,interpolation=cv.INTER_CUBIC)
        hi=large.max(2)
        gray=cv.cvtColor(large,cv.COLOR_RGB2GRAY)
        primary=large[:,:,2] if np.mean(large[:,:,2])>np.mean(large[:,:,1])*1.3 and np.mean(large[:,:,2])>180 and w<3*h else large[:,:,1]
        for j,channel in enumerate([gray,hi,large.min(2),primary]):
            normalized=cv.normalize(channel,None,0,255,cv.NORM_MINMAX)
            _,binary=cv.threshold(normalized,0,255,cv.THRESH_BINARY+cv.THRESH_OTSU)
            if j in (0,3):
                binary=normalized
            if np.median(binary)>127:
                binary=255-binary
            a=600*j+20
            page[i*height+10:i*height+59,a:a+target[0]]=255-binary
    results={}
    for w in reader(Image.fromarray(page).convert("RGB")):
        row=(w["y"]+w["h"]//2)//height
        col=w["x"]//600
        if 0<=row<len(candidates) and w["h"]>7:
            results.setdefault((row,col),[]).append(w["text"])
    for i,b in enumerate(candidates[:40]):
        options=[" ".join(results.get((i,j),[])).strip() for j in range(4)]
        options=[t.strip(" ,.;:") for t in options if re.fullmatch(r"[\w /.,+%€$-]+",t)]
        old=b["text"] or ""
        choices=[s for s in options if s and (b["role"]!="Wert" or re.search(r"\d",s))]
        if not choices:
            continue
        candidate,hits=Counter(choices).most_common(1)[0]
        if b["role"]=="Wert":
            if not old:
                candidate=next((t for t in choices if t.isdigit()),candidate)
            elif old.isdigit():
                candidate=next((t for t in choices if t.isdigit() and old in t and len(t)==len(old)+1),candidate)
        if not old and any("/" in t for t in choices):
            candidate=max((t for t in choices if "/" in t),key=len)
        # Ein diagonaler Trennstrich vor der Zahl wird häufig als 1 gelesen.
        if not old and candidate.startswith("1") and candidate.isdigit() and len(candidate)>1:
            patch=image[b["y"]:b["y"]+b["h"],b["x"]:b["x"]+b["w"]//3]
            lines=cv.HoughLinesP(cv.Canny(cv.cvtColor(patch,cv.COLOR_RGB2GRAY),30,80),
                                 1,np.pi/180,threshold=max(5,b["h"]//3),minLineLength=b["h"]*.55,maxLineGap=2)
            if lines is not None and any(-.57<(x2-x1)/(y2-y1)<-.16 for x1,y1,x2,y2 in lines[:,0] if y2!=y1):
                candidate="/ "+candidate[1:]
        if (not old or (old in candidate and len(candidate)>len(old)) or
                (old.lower()==candidate.lower() and hits>=2)):
            b.update(kind="text",text=candidate,tentative=hits<2 and old!=candidate)


class Layers:
    def __init__(self, rgb, words):
        self.im = np.asarray(rgb)
        self.h, self.w = self.im.shape[:2]
        self.edge = cv.morphologyEx(self.im, cv.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).max(2)
        self.words = words
        self.items = []

    def add(self, box, role, kind="image", parent=None, text=None, tentative=False):
        x, y, w, h = (round(v) for v in box[:4])
        x, y = max(0, min(x, self.w-1)), max(0, min(y, self.h-1))
        b = dict(x=x, y=y, w=max(1,min(w,self.w-x)), h=max(1,min(h,self.h-y)),
                 role=role, kind=kind, parent=parent, text=text, tentative=tentative)
        self.items.append(b)
        return len(self.items)-1

    def text(self, box, role, parent=None, value=None):
        candidates = hit(box,self.words)
        if not value and candidates:
            value = " ".join(a["text"] for a in sorted(candidates, key=lambda a:a["x"]))
        return self.add(box, role, "text" if value else "image", parent, value, not value)

    def cards(self):
        cells = square_lattice(self.edge)
        if not cells:
            return
        # Untere Beschriftung und Wertezeile aus wiederholten Wortpositionen schätzen.
        def offsets(low, high):
            return [(w["y"]+w["h"]/2-y)/s for x,y,s in cells
                    for w in hit((x-s*.32,y+low*s,s*.64,(high-low)*s),self.words)
                    if w["h"] < s*.23]
        labels, tags = offsets(.14,.34), offsets(.38,.56)
        label_y = median(labels) if labels else None
        tag_y = median(tags) if len(tags)>=3 else None
        for x,y,s in cells:
            root = self.add((x-s/2,y-s/2,s,s),"Karte","panel")
            r = round(s*.3)
            if (self.edge[y-r:y+r,x-r:x+r]>50).mean() < .15:
                continue
            end = label_y if label_y else .45
            self.add((x-.51*s,y-.54*s,1.02*s,s*(.54+end)), "Porträt", parent=root)
            a,b=round(x+s*.15),round(y-s*.42)
            corner=self.im[max(0,b):max(0,b)+round(s*.24),a:a+round(s*.28)]
            accent=(corner[:,:,0]>154)&(corner[:,:,1]>155)&(corner[:,:,2]<165)
            for dx,dy,l,k,n in blobs(accent,3,3):
                if .08*s<min(l,k) and max(l,k)<.2*s and .13<n/(l*k)<.65:
                    self.add((a+dx-4,b+dy-4,l+8,k+8),"Markierung",parent=root)
            if label_y is not None:
                box = (x-s*.36,y+(label_y-.1)*s,s*.72,s*.2)
                self.text(box, "Name", root)
            if tag_y is not None:
                ty = y+tag_y*s
                pill = self.add((x-s*.265,ty-s*.1,s*.53,s*.2),"Abzeichen","panel",root)
                for dx, role in [(-.20,"Beschriftung"),(0,"Wert")]:
                    self.text((x+dx*s,ty-s*.08,s*.20,s*.16),role,pill)

    def sidebars(self):
        # Zwei lange Linien mit denselben Endpunkten begrenzen häufig eine Werteliste.
        scale = self.h/1080
        parts = blobs(self.edge>34, max(3,round(5*scale)|1),3)
        bars = [b for b in parts if .09*self.w<b[2]<.46*self.w and b[2]>15*b[3] and b[3]>2]
        used = set()
        for x,y,w,h,n in bars:
            if x in used:
                continue
            below=[b for b in bars if abs(b[0]-x)<.035*w and abs(b[2]-w)<.08*w and .16*w<b[1]-y<1.8*w]
            if not below:
                continue
            bottom=min(below,key=lambda b:b[1])
            segments = [b for b in parts if x-.04*w<=b[0] and b[0]+b[2]<=x+1.05*w
                        and y-.56*w<b[1]<bottom[1]+1.2*w and .029*w<b[3]<.124*w and b[2]<.62*w]
            rows=[]
            for b in sorted(segments,key=lambda b:b[1]+b[3]/2):
                center=b[1]+b[3]/2
                if not rows or center-rows[-1][0] > .051*w:
                    rows.append((center,[]))
                rows[-1][1].append(b)
            rows=[(cy,sorted(line)) for cy,line in rows if len(line)>=2 and min(b[0] for b in line)<x+.12*w]
            mid = [cy for cy,line in rows if y<cy<bottom[1]]
            if len(mid)<2:
                continue
            used.add(x)
            self.add((x,y+h*.19,w,h*.62),"Fortschritt","panel")
            bx,by,bw,bh,_=bottom
            self.add((bx,by+bh*.27,bw,bh*.46),"Trennlinie","panel")
            for cy,line in rows:
                owner = None
                band = [yy for yy,ls in rows if (yy>bottom[1])==(cy>bottom[1]) and yy>y]
                gap = median(np.diff(band)) if len(band)>1 else .16*w
                if cy>y:
                    if gap>.31*w or (cy>bottom[1] and cy-bottom[1] > gap*(len(band)+.6)):
                        continue
                    action=cy>bottom[1] and len(line)==2 and line[1][0]<x+.35*w
                    owner=self.add((x,cy-.38*gap,w,.76*gap),"Taste" if action else "Wertezeile",
                                   "action" if action else "panel",text=next((a["text"] for a in hit(line[1], self.words)),None) if action else None)
                for i,part in enumerate(line):
                    a,b,l,k,_ = part
                    # Lange Werte rechts einer Liste rechtsbündig auf ein gemeinsames Feld setzen.
                    if owner is not None and i>=2 and a+l>x+.91*w:
                        self.text((x+.66*w,cy-.28*gap,.34*w,.56*gap),"Wert",owner)
                    elif l<k*.32:
                        self.add((a+l*.26,b+k*.06,l*.48,k*.88),"Trennlinie","panel",owner)
                    elif l<k*1.55 and (owner is None or i==0):
                        if owner is not None:
                            side=max(k+3,gap*.51)
                            self.add((a+l/2-side/2,cy-side*.39,side,side),"Icon",parent=owner)
                        else:
                            self.add((a-1,b-1,l+2,k+2),"Icon")
                    else:
                        # Bei aneinanderliegenden Wörtern die OCR-Grenzen behalten.
                        words=hit(part,self.words)
                        if len(words)>=2:
                            right=max(v["x"]+v["w"] for v in words)
                            if a+l-right > k:
                                self.text((right+2,b,a+l-right-2,k),"Wert",owner)
                            continue
                        if owner is not None:
                            l=max(l,(.30 if len(line)==2 else .17)*w)
                            k=max(k,.51*gap)
                            b=cy-k/2
                        self.text((a-1,b-1,l+2,k+2),"Beschriftung",owner)

    def objects(self):
        for x,y,w,h,n in blobs(self.edge>27,7,3):
            if .22*self.h<h<.86*self.h and .16*self.w<w<.61*self.w and .38<w/h<1.4 and n/(w*h)>.10:
                if not hit((x,y,w,h),self.words):
                    self.add((x,y,w,h),"Motiv")

    def tooltips(self):
        # Dunkle, schwebende Flächen mit heller Kopfkante und einer schmalen Leiste.
        lines = cv.morphologyEx(np.uint8(self.edge>26),cv.MORPH_OPEN,np.ones((1,max(18,self.w//45)),np.uint8))
        bands=[b for b in blobs(lines) if self.w*.075<b[2]<self.w*.48 and b[3]<b[2]*.07]
        bright = self.im.max(2)
        for x,y,w,h,_ in bands:
            bars=[b for b in bands if .19*w<b[1]-y<1.1*w and .63*w<b[2]<.98*w and abs(x+w/2-b[0]-b[2]/2)<.06*w]
            if not bars:
                continue
            bx,by,bw,bh,_=min(bars,key=lambda b:b[1])
            height=by+bh-y
            if np.median(bright[y:by,x:x+w])>99 or len(hit((x,y,w,height),self.words))<3:
                continue
            root=self.add((x,y,w,height+bh),"Tooltip","panel")
            self.add((bx,by,bw,bh),"Fortschritt","panel",root)
            u=max(1,round(w/100))
            pieces=sorted((x+a,y+b,l,k) for a,b,l,k,n in
                blobs(bright[y+bh:by,x:x+w]>128, max(3,round(w/56)),1)
                if u*2.6<k<height*.42 and l>=u and n>u*u*2 and a>u and a+l<w-u)
            pieces=[(a,b+bh,l,k) for a,b,l,k in pieces]
            for a,b,l,k in pieces:
                if l<k*.55:
                    continue
                # Schmale Bruchstriche mit der folgenden Zahl zusammenfassen.
                left=[v for v in pieces if v[2]<v[3]*.55 and abs(v[1]-b)<u and 0<a-v[0]-v[2]<u*3]
                if left:
                    l+=a-left[0][0]
                    a=left[0][0]
                if l<k*1.55 or k<height*.079:
                    self.add((a-u,b-u,l+2*u,k+2*u),"Icon",parent=root)
                    continue
                box=(a-u,b-u,l+2*u,k+2*u)
                words=[q for q in hit(box,self.words) if q["h"]<k*2.5]
                value=max(words,key=lambda q:q["h"])["text"] if words else None
                if left and value and value.isdigit():
                    value="/ "+value
                self.text(box,"Beschriftung",root,value)
            # Dünne senkrechte Striche in den Zwischenräumen zwischen zwei Einträgen.
            gray = bright.astype(np.int16)
            for a,b,l,k in pieces:
                if k<height*.08 or l<k*2:
                    continue
                right=[q for q in pieces if q[0]>a+l and abs(b-q[1])<k/2]
                if not right:
                    continue
                gap=right[0][0]-a-l
                if not k*.94<gap<k*2.5:
                    continue
                start=a+l+u
                strip=gray[b:b+k,start:right[0][0]-u]
                projection=strip.mean(0)
                if len(projection)<3 or projection.max()-np.median(projection)<15:
                    continue
                self.add((start+int(projection.argmax()),b-u, max(1,round(u*.67)),k+u*2),"Trennlinie","panel",root)

    def search_controls(self):
        for word in self.words:
            if not word["text"].casefold().startswith(("search","suche","suchen","buscar","recherch")):
                continue
            x,y,h=word["x"],word["y"],word["h"]
            cy=y+h/2
            close=[v for v in self.words if v["text"].casefold()=="x" and v["x"]>x and abs(v["y"]+v["h"]/2-cy)<2*h]
            left=max(0,x-10*h)
            top=max(0,round(cy-h*1.7))
            icons=[(left+a,top+b,w,k) for a,b,w,k,n in blobs(self.im[top:round(cy+1.7*h),left:x].min(2)>155,3,3)
                   if h*.55<w<h*2 and h*.65<k<h*2 and abs(top+b+k/2-cy)<h]
            if not icons:
                continue
            a,b,w,k=max(icons)
            side=max(h*3.2,w*2)
            start=round(a+w/2-side/2)
            end=min(self.w,close[0]["x"]-h*2 if close else x+max(word["w"]*2,side*3))
            if end-x<word["w"]:
                continue
            owner=self.add((start,cy-side/2,end-start,side),"Suchfeld","panel",tentative=True)
            self.add((a-3,b-3,w+6,k+6),"Icon",parent=owner)
            self.text((x-h*.22,y-h*.44,word["w"]+.44*h,h*1.88),"Suchfeld",owner,word["text"])
            for c,d,l,f in icons:
                if 0<start-c<side*1.5:
                    button=self.add((c+l/2-side/2,cy-side*.36,side,side*.9),"Filter","action",tentative=True)
                    self.add((c-3,d-4,l+6,f+6),"Icon",parent=button)

    def footer(self):
        # Videoleiste und UI können sich überkreuzen. Nur bei einem Zeitstempel auswerten.
        import re
        stamps=[v for v in self.words if re.fullmatch(r"\d+:\d\d",v["text"]) and v["y"]>self.h*.9]
        if not stamps:
            return
        end=min(w["y"] for w in stamps)
        start=max(0,end-round(self.h*.06))
        pieces=sorted((x,start+y,w,h) for x,y,w,h,n in blobs(self.im[start:end].min(2)>132,6,3)
                      if h>.014*self.h and w>self.h*.012 and w<self.w*.24)
        for a,b in zip(pieces,pieces[1:]):
            x,y,w,h=a
            sx,sy,sw,sh=b
            if w<h*2.5 or not .6<sw/sh<1.4 or sx-x-w>h or not hit(a,self.words):
                continue
            self.text((x-3,y-3,w+6,h+6),"Beschriftung")
            self.add((sx-3,sy-1,sw+6,sh+2),"Icon")
            region=self.im[sy:sy+sh,sx+sw+4:min(self.w,sx+6*sh)]
            cols=np.flatnonzero((region.min(2)>113).mean(0)>.34)
            if len(cols)>3:
                self.text((sx+sw+cols[0]+1,sy,cols[-1]-cols[0]+8,sh+4),"Wert")

    def detect(self):
        self.objects()
        self.cards()
        self.sidebars()
        self.search_controls()
        self.tooltips()
        self.footer()
        return self.items[:120]
