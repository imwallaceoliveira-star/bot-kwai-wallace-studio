"""Local, cancellable suggestions. Never modifies original media."""
import math
from pathlib import Path
import re
import subprocess
import tempfile
import time
from statistics import median
from PIL import Image
from wallace_core import Cancelled

def run(args,cancel,timeout=60):
    from wallace_editor import executable,FLAGS
    with tempfile.TemporaryFile() as log:
        process=subprocess.Popen([executable('ffmpeg'),'-hide_banner','-nostdin',*args],stdout=subprocess.DEVNULL,stderr=log,creationflags=FLAGS)
        try:
            deadline=time.monotonic()+timeout
            while process.poll() is None:
                if cancel.wait(.1): raise Cancelled()
                if time.monotonic()>deadline: raise ValueError('A análise demorou demais. Tente um vídeo menor.')
            if process.returncode: raise ValueError('Não foi possível analisar este vídeo.')
            log.seek(0);return log.read(8*1024*1024).decode('utf-8',errors='replace')
        finally:
            if process.poll() is None: process.kill();process.wait(timeout=10)

def validate_source(source):
    p=Path(source['path'])
    if not p.is_file() or p.stat().st_size!=source['size'] or p.stat().st_mtime_ns!=source['modified']:
        raise ValueError('O original mudou. Importe o vídeo novamente.')


def line_energy_profile(picture):
    """Per-line high-frequency energy from the same five sampled frames; no OCR."""
    im=picture.convert('L')
    w,h=im.size
    pixels=im.load()
    start=max(1,int(w*.12))
    end=min(w-1,int(w*.88))
    densities=[]
    energies=[]
    for y in range(h):
        strengths=[abs(pixels[x,y]-pixels[x-1,y]) for x in range(start,end)]
        size=max(1,len(strengths))
        densities.append(sum(v>=55 for v in strengths)/size)
        energies.append(sum(strengths)/size)
    return densities,energies


def text_spans(picture):
    """Conservative candidate text strips: short clusters of dense sharp edges.

    This is not text recognition. A strip is only confirmed when seen in
    at least three out of five frames by borders().
    """
    _,h=picture.size
    density,energy=line_energy_profile(picture)
    bands=[]
    for side,start,end in (('top',int(h*.035),int(h*.43)),
                           ('bottom',int(h*.57),int(h*.965))):
        eligible=[]
        for y in range(start,end):
            # Thin high-contrast strokes. Very broad high texture is likely a scene.
            d=density[y]
            eligible.append(.029 <= d <= .29 and energy[y]>=3.2)
        spans=[]
        opened=None
        misses=0
        for i,ok in enumerate(eligible):
            y=start+i
            if ok:
                if opened is None:opened=y
                misses=0
            elif opened is not None:
                misses+=1
                if misses>=3:
                    right=y-misses+1
                    if 3<=right-opened<=int(h*.19):
                        spans.append((opened,right))
                    opened=None;misses=0
        if opened is not None:
            right=end-misses
            if 3<=right-opened<=int(h*.19):spans.append((opened,right))
        # Adjacent rows belong to a single phrase (including two text lines).
        merged=[]
        for a,b in spans:
            if merged and a-merged[-1][1]<=max(3,int(h*.018)):
                merged[-1]=(merged[-1][0],b)
            else:merged.append((a,b))
        for a,b in merged:
            if b-a>int(h*.21):continue
            inside=sum(density[a:b])/max(1,b-a)
            outer=list(density[max(start,a-int(h*.045)):a])+list(density[b:min(end,b+int(h*.045))])
            baseline=sorted(outer)[len(outer)//2] if outer else 0
            if inside<max(.036,baseline*1.55):continue
            bands.append(dict(y0=a,y1=b,side=side,score=min(1.0,.50+inside*2.4)))
    return bands


def stable_text_band(frames,side):
    """Y coordinates normalized to the sampled frame, >=3 supporting frames."""
    candidates=[]
    for index,(h,bands) in enumerate(frames):
        for band in bands:
            if band['side']==side:
                candidates.append((index,band['y0']/h,band['y1']/h,band['score']))
    best=None
    for _,a,b,_ in candidates:
        matches=[]
        for frame_index in set(x[0] for x in candidates):
            alternatives=[x for x in candidates if x[0]==frame_index
                          and abs(((x[1]+x[2])/2)-((a+b)/2))<=.035]
            if alternatives:
                matches.append(min(alternatives,key=lambda x:abs((x[1]+x[2])/2-(a+b)/2)))
        if len(matches)<3:continue
        ys=sorted(x[1] for x in matches)
        ends=sorted(x[2] for x in matches)
        # Tightness reduces confidence if the inferred strip moves between frames.
        jitter=max(ys)-min(ys)
        confidence=round(min(.96,(len(matches)/5)*.82+(1-min(1,jitter/.035))*.13),2)
        chosen=dict(y0=round(ys[len(ys)//2],4),y1=round(ends[len(ends)//2],4),
                    confidence=confidence,frames=len(matches))
        if best is None or confidence>best['confidence']:
            best=chosen
    return best


def uniform_edges(picture):
    im=picture.convert('L');w,h=im.size;pixels=im.load()
    def solid(values):
        return max(sum(v<22 for v in values),sum(v>242 for v in values))>=len(values)*.98
    def extent(horizontal,reverse):
        total=h if horizontal else w;result=0
        for pos in range(int(total*.45)):
            at=total-1-pos if reverse else pos
            values=[pixels[x,at] for x in range(w)] if horizontal else [pixels[at,y] for y in range(h)]
            if not solid(values):break
            result+=1
        return result/total*100 if result>=2 else 0
    def profiles():
        bright=[];dark=[];means=[];detail=[]
        for y in range(h):
            values=[pixels[x,y] for x in range(w)]
            bright.append(sum(v>220 for v in values)/w)
            dark.append(sum(v<35 for v in values)/w)
            means.append(sum(values)/w)
            detail.append(sum(abs(values[x+1]-values[x]) for x in range(w-1))/max(1,w-1))
        return bright,dark,means,detail

    def graphic_band_crop(bright,dark,means,side):
        # Legendas fixas podem vir sobre um fundo desfocado, sem tocar a borda
        # do quadro. Detecta uma faixa horizontal clara/escura pelo contraste
        # com as cenas imediatamente antes e depois dela.
        start,end=(int(h*.04),int(h*.44)) if side=='top' else (int(h*.56),int(h*.96))
        good=[]
        for y in range(start,end):
            light=bright[y]>=.52 and means[y]>=150 and dark[y]<.34
            shade=dark[y]>=.52 and means[y]<=105 and bright[y]<.34
            good.append(light or shade)
        runs=[];run_start=None;misses=0
        for offset,is_good in enumerate(good):
            y=start+offset
            if is_good:
                if run_start is None:run_start=y
                misses=0
            elif run_start is not None:
                misses+=1
                if misses>2:
                    run_end=y-misses+1
                    if run_end-run_start>=max(12,int(h*.045)):
                        runs.append((run_start,run_end))
                    run_start=None;misses=0
        if run_start is not None:
            run_end=end-misses
            if run_end-run_start>=max(12,int(h*.045)):
                runs.append((run_start,run_end))
        if not runs:return 0.0
        candidates=runs if side=='top' else list(reversed(runs))
        for a,b in candidates:
            inner=range(a,b)
            light=sum(bright[y] for y in inner)/max(1,b-a)
            shade=sum(dark[y] for y in range(a,b))/max(1,b-a)
            mode='light' if light>=shade else 'dark'
            dominance=light if mode=='light' else shade
            mean=sum(means[y] for y in range(a,b))/max(1,b-a)
            if dominance<.68 or (mode=='light' and mean<165) or (mode=='dark' and mean>95):
                continue
            span=max(3,int(h*.025))
            before=range(max(0,a-span),a)
            after=range(b,min(h,b+span))
            if not before or not after:continue
            before_mean=sum(means[y] for y in before)/len(before)
            after_mean=sum(means[y] for y in after)/len(after)
            contrast=max(abs(mean-before_mean),abs(mean-after_mean))/255
            if contrast<.10:continue
            return (b if side=='top' else h-a)/h*100
        return 0.0

    def blurred_padding_crop(detail,side):
        # Reels montados com o conteúdo nítido no centro e cópias desfocadas
        # acima/abaixo não têm faixas pretas uniformes. O gradiente horizontal
        # separa o fundo desfocado da imagem principal sem depender da cor.
        center=sorted(detail[int(h*.34):int(h*.66)])
        if not center:return 0.0
        baseline=center[len(center)//2]
        if baseline<1.8:return 0.0
        threshold=max(1.15,baseline*.30)
        step=max(3,int(h*.015))
        limit=int(h*.46)
        blocks=[]
        if side=='top':positions=range(0,limit,step)
        else:positions=range(h-step,max(0,h-limit),-step)
        for pos in positions:
            a=max(0,pos) if side=='top' else max(0,pos)
            b=min(h,a+step)
            if b<=a:continue
            blocks.append((a,b,sum(detail[a:b])/(b-a)))
        for i in range(max(0,len(blocks)-3)):
            streak=blocks[i:i+3]
            if len(streak)==3 and all(row[2]>=threshold for row in streak):
                boundary=streak[0][0] if side=='top' else streak[-1][1]
                amount=(boundary if side=='top' else h-boundary)/h*100
                return amount if amount>=5 else 0.0
        return 0.0
    # All-dark/white frames carry no evidence of framing.
    if solid(list(im.getdata())): return None
    bright,dark,means,detail=profiles()
    top=max(extent(True,False),graphic_band_crop(bright,dark,means,'top'),blurred_padding_crop(detail,'top'))
    bottom=max(extent(True,True),graphic_band_crop(bright,dark,means,'bottom'),blurred_padding_crop(detail,'bottom'))
    # SECURITY FIRST: never classify a likely high-frequency text strip
    # as disposable padding, even if surrounded by a blurred background.
    for band in text_spans(picture):
        safety=max(2,int(h*.012))
        if band['side']=='top' and top*h/100>band['y0']-safety:
            top=max(0,(band['y0']-safety)/h*100)
        if band['side']=='bottom' and (h-bottom*h/100)<band['y1']+safety:
            bottom=max(0,(h-band['y1']-safety)/h*100)
    return dict(top=top,bottom=bottom,left=extent(False,False),right=extent(False,True))

def moving_content_rect(frames):
    """Find a stable moving video box inside a mostly static portrait layout."""
    if len(frames)<4:return None
    gray=[frame.convert('L') for frame in frames]
    width,height=gray[0].size
    if width<32 or height<64 or any(frame.size!=(width,height) for frame in gray):return None
    pixels=[frame.load() for frame in gray]
    x0,x1=round(width*.05),round(width*.95)
    y0,y1=round(height*.05),round(height*.95)
    row_scores=[];col_scores=[]
    for y in range(height):
        total=sum(sum(abs(a[x,y]-b[x,y]) for x in range(x0,x1)) for a,b in zip(pixels,pixels[1:]))
        row_scores.append(total/max(1,(len(pixels)-1)*(x1-x0)))
    for x in range(width):
        total=sum(sum(abs(a[x,y]-b[x,y]) for y in range(y0,y1)) for a,b in zip(pixels,pixels[1:]))
        col_scores.append(total/max(1,(len(pixels)-1)*(y1-y0)))

    def smooth(values):
        radius=max(1,round(len(values)*.004))
        return [median(values[max(0,i-radius):min(len(values),i+radius+1)]) for i in range(len(values))]

    def center_run(values):
        size=len(values);ordered=sorted(smooth(values));core=ordered[min(size-1,round(size*.82))]
        if core<2.5:return None
        threshold=max(1.25,core*.18);active=[value>=threshold for value in smooth(values)]
        max_gap=max(2,round(size*.012));i=0
        while i<size:
            if active[i]:i+=1;continue
            start=i
            while i<size and not active[i]:i+=1
            if start>0 and i<size and i-start<=max_gap:active[start:i]=[True]*(i-start)
        runs=[];start=None
        for i,value in enumerate(active+[False]):
            if value and start is None:start=i
            elif not value and start is not None:
                if i-start>=size*.16:runs.append((start,i))
                start=None
        if not runs:return None
        midpoint=size*.5
        start,end=min(runs,key=lambda pair:(0 if pair[0]<=midpoint<=pair[1] else abs((pair[0]+pair[1])*.5-midpoint),-(pair[1]-pair[0])))
        if start>size*.40 or end<size*.60:return None
        inside=median(values[start:end])
        before=median(values[max(0,start-round(size*.12)):start]) if start else inside
        after=median(values[end:min(size,end+round(size*.12))]) if end<size else inside
        contrast=min(inside/max(1,before),inside/max(1,after))
        if inside<2.5 or contrast<1.7:return None
        # Keep only a thin safety margin so static template artwork stays out
        # of the extracted moving-video rectangle without clipping its edge.
        margin=max(1,round(size*.008));start=max(0,start-margin);end=min(size,end+margin)
        leading=start/size*100 if start/size>=.05 else 0.0
        trailing=(size-end)/size*100 if (size-end)/size>=.05 else 0.0
        if leading>45 or trailing>45:return None
        confidence=round(min(.97,.65+min(4,contrast)*.08),2)
        return leading,trailing,confidence

    vertical=center_run(row_scores);horizontal=center_run(col_scores)
    if vertical or horizontal:
        top,bottom=vertical[:2] if vertical else (0.0,0.0)
        left,right=horizontal[:2] if horizontal else (0.0,0.0)
        confidence=min(value[2] for value in (vertical,horizontal) if value)
        method='moving-content-rectangle'
    else:
        # A blurred copy of the scene can move along with the real frame, so
        # motion alone may connect the top/bottom padding to the main image.
        # Require both temporal change and horizontal/vertical sharpness to
        # identify the actual scene rectangle. Static headline bands have
        # sharp edges but no motion; blurred padding moves but has few edges.
        row_detail=[];col_detail=[]
        for y in range(height):
            row_detail.append(sum(sum(abs(frame[x,y]-frame[x-1,y]) for x in range(x0+1,x1))
                                  for frame in pixels)/max(1,len(pixels)*(x1-x0-1)))
        for x in range(width):
            col_detail.append(sum(sum(abs(frame[x,y]-frame[x,y-1]) for y in range(y0+1,y1))
                                  for frame in pixels)/max(1,len(pixels)*(y1-y0-1)))

        def textured_run(motion,detail):
            size=len(motion)
            motion=smooth(motion);detail=smooth(detail)
            middle=range(round(size*.2),round(size*.8))
            motion_core=sorted(motion[i] for i in middle)
            detail_core=sorted(detail[i] for i in middle)
            if not motion_core or not detail_core:return None
            motion_level=motion_core[min(len(motion_core)-1,round(len(motion_core)*.78))]
            detail_level=detail_core[min(len(detail_core)-1,round(len(detail_core)*.78))]
            motion_floor=max(1.5,motion_level*.10)
            detail_floor=max(.65,detail_level*.18)
            active=[motion[i]>=motion_floor and detail[i]>=detail_floor for i in range(size)]
            max_gap=max(2,round(size*.008));i=0
            while i<size:
                if active[i]:i+=1;continue
                start=i
                while i<size and not active[i]:i+=1
                if start>0 and i<size and i-start<=max_gap:active[start:i]=[True]*(i-start)
            runs=[];start=None
            for i,value in enumerate(active+[False]):
                if value and start is None:start=i
                elif not value and start is not None:
                    if i-start>=size*.16:runs.append((start,i))
                    start=None
            midpoint=size*.5
            runs=[pair for pair in runs if pair[0]<=midpoint<=pair[1]]
            if not runs:return None
            start,end=max(runs,key=lambda pair:pair[1]-pair[0])
            if start<size*.05 or end>size*.95:return None
            inside_motion=median(motion[start:end])
            inside_detail=median(detail[start:end])
            outside_motion=median(motion[:start]+motion[end:])
            outside_detail=median(detail[:start]+detail[end:])
            if inside_motion<motion_floor or inside_detail<detail_floor:return None
            if inside_motion<max(2.0,outside_motion*1.12) or inside_detail<max(.7,outside_detail*1.35):return None
            # Inset the box slightly so compression noise and the first/last
            # blurred rows do not carry adjacent captions into the crop.
            margin=max(1,round(size*.008))
            start=min(size,start+margin);end=max(start,end-margin)
            leading=start/size*100 if start/size>=.05 else 0.0
            trailing=(size-end)/size*100 if (size-end)/size>=.05 else 0.0
            if leading>45 or trailing>45:return None
            return leading,trailing,.82

        vertical=textured_run(row_scores,row_detail)
        horizontal=textured_run(col_scores,col_detail)
        if not vertical and not horizontal:return None
        top,bottom=vertical[:2] if vertical else (0.0,0.0)
        left,right=horizontal[:2] if horizontal else (0.0,0.0)
        confidence=min(value[2] for value in (vertical,horizontal) if value)
        method='motion-detail-rectangle'
    if max(top,bottom,left,right)<5:return None
    return dict(top=round(top,1),bottom=round(bottom,1),left=round(left,1),right=round(right,1),
                confidence=confidence,method=method)


def borders(source,cancel):
    validate_source(source);samples=[];activity_frames=[]
    sampled_bands=[]
    with tempfile.TemporaryDirectory(prefix='wallace-borders-') as tmp:
        for index,fraction in enumerate((.08,.25,.5,.75,.92)):
            position=source.get('start',0)+source['duration']*fraction
            frame=Path(tmp)/(str(index)+'.png')
            run(['-v','error','-y','-ss',str(position),'-protocol_whitelist','file,pipe','-i',source['path'],'-vf','scale=320:-2','-frames:v','1',str(frame)],cancel)
            if frame.exists():
                with Image.open(frame) as im:
                    value=uniform_edges(im)
                    activity_frames.append(im.convert('L').copy())
                    candidates=text_spans(im)
                    sampled_bands.append((im.height,candidates))
                if value is not None:samples.append(value)
    crop={key:round(max(0,min(s[key] for s in samples)-.5),1) if len(samples)>=3 else 0 for key in ('top','bottom','left','right')}
    edge_samples={key:[round(float(s.get(key,0)),1) for s in samples] for key in ('top','bottom')}
    text_top=stable_text_band(sampled_bands,'top')
    text_bottom=stable_text_band(sampled_bands,'bottom')
    content_rect=moving_content_rect(activity_frames)
    if content_rect and content_rect['confidence']>=.76:
        # A stable moving rectangle is stronger evidence than a generic
        # border/blur heuristic, so use its four edges as the crop suggestion.
        # Static headline/caption overlays do not move with the scene, though;
        # never let the motion detector crop through text found in the same
        # sampled frames.
        crop.update({key:content_rect[key] for key in ('top','bottom','left','right')})
    frame_height=sampled_bands[0][0] if sampled_bands else None
    # Keep this guard outside the moving-rectangle branch: conservative edge
    # suggestions can crop static, burned-in captions too.
    if frame_height:
        safety=max(2,round(frame_height*.012))
        protected_edges={}
        if text_top:
            protected_edges['top']=max(0.0,(text_top['y0']*frame_height-safety)/frame_height*100)
            crop['top']=min(crop['top'],protected_edges['top'])
        if text_bottom:
            protected_edges['bottom']=max(0.0,(frame_height-text_bottom['y1']*frame_height-safety)/frame_height*100)
            crop['bottom']=min(crop['bottom'],protected_edges['bottom'])
        if content_rect and protected_edges:
            content_rect=dict(content_rect,**{edge:round(crop[edge],1) for edge in protected_edges})
    def pixels(band):
        return dict(y0=round(band['y0']*frame_height),y1=round(band['y1']*frame_height),
                    confianca=band['confidence'],amostras=band['frames']) if band and frame_height else None
    # Detecting a strip does not guarantee that both strips will fit in the
    # viewport. Frontend previews and checks constraints before application.
    classifications=[]
    for side in ('top','bottom'):
        line=crop[side]
        protected=text_top if side=='top' else text_bottom
        category='texto protegido' if protected else ('borda uniforme ou desfocada' if line else 'sem corte')
        classifications.append(dict(lado=side,tipo=category,recorte_percentual=line))
    if content_rect:
        message='Quadro da cena reconhecido por movimento e nitidez; tarjas e preenchimentos externos ficam fora do recorte.'
    elif text_top or text_bottom:
        message='Faixas de alto contraste preservadas. Confira o enquadramento antes de aplicar.'
    elif any(crop.values()):
        message='Sugestão conservadora de faixas fixas. Confira a prévia antes de exportar.'
    else:
        message='Não encontrei bordas ou texto estáveis. Mantenha o quadro original.'
    return dict(crop=crop,samples=len(samples),edge_samples=edge_samples,content_rect=content_rect,
                frame_height=frame_height,faixa_texto_topo=pixels(text_top),
                faixa_texto_rodape=pixels(text_bottom),classificacoes=classifications,
                smart_status='detected' if text_top else 'no_text',
                message=message)

def segments(duration,cuts,maximum,minimum):
    if not all(math.isfinite(v) for v in (duration,maximum,minimum)) or not 1<=minimum<=maximum<=600 or duration<=0:
        raise ValueError('Use durações entre 1 e 600 segundos, com mínimo menor ou igual ao máximo.')
    points=sorted(set(round(t,3) for t in cuts if minimum<=t<duration))
    result=[];start=0.
    while start<duration-.001:
        limit=min(duration,start+maximum)
        if duration-start<=maximum:end=duration;reason='Final do vídeo'
        else:
            choices=[t for t in points if start+minimum<=t<=limit]
            end=choices[-1] if choices else limit
            reason='Mudança de cena' if choices else 'Limite de duração'
        result.append(dict(start=round(start,3),end=round(end,3),duration=round(end-start,3),reason=reason));start=end
        if len(result)>200:raise ValueError('Mais de 200 trechos. Aumente a duração máxima.')
    if len(result)>1 and result[-1]['duration']<minimum:
        previous=result[-2];last=result[-1]
        if last['end']-previous['start']<=maximum:
            previous.update(end=last['end'],duration=round(last['end']-previous['start'],3),reason='Final agrupado');result.pop()
        elif previous['duration']+last['duration']>=minimum*2:
            boundary=round(last['end']-minimum,3)
            previous.update(end=boundary,duration=round(boundary-previous['start'],3),reason='Ajuste para evitar sobra curta')
            last.update(start=boundary,duration=round(last['end']-boundary,3))
    return result

def scenes(source,cancel,maximum=60,minimum=5,sensitivity=.3):
    validate_source(source)
    segments(source['duration'],[],maximum,minimum)
    if not math.isfinite(sensitivity) or not .1<=sensitivity<=.8:raise ValueError('Sensibilidade inválida.')
    if source['duration']>7200:raise ValueError('Analise vídeos de até duas horas por vez.')
    log=run(['-v','info','-ss',str(source.get('start',0)),'-protocol_whitelist','file,pipe','-i',source['path'],'-t',str(source['duration']),
             '-an','-vf',f"scale=160:-2,fps=5,select='gt(scene,{sensitivity})',showinfo",'-f','null','-'],cancel,timeout=600)
    cuts=[float(t) for t in re.findall(r'pts_time:([0-9.]+)',log)]
    return dict(segments=segments(source['duration'],cuts,maximum,minimum),cuts=len(cuts),maximum=maximum,message='Mudanças visuais sugeridas. Cortes por duração podem interromper uma fala; revise os trechos.')
