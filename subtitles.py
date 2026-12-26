"""Select a timed text track and keep only dialogue already reached on the chosen cut."""
import html
import re
from urllib.parse import quote, urlencode

def track(details,source,index):
    sources=details.get('MediaSources') or []
    match=next((s for s in sources if s.get('Id')==source),None)
    if sources and not match:return None
    streams=(match or {}).get('MediaStreams') or details.get('MediaStreams') or []
    text=[s for s in streams if s.get('Type')=='Subtitle' and s.get('IsTextSubtitleStream')
          and isinstance(s.get('Index'),int)]
    selected=next((s for s in text if s['Index']==index),None)
    return selected or min(text,key=lambda s:(bool(s.get('IsForced')),
        (s.get('Language') or '').lower() not in ('eng','en'),not s.get('IsDefault')),default=None)

def seconds(stamp):
    parts=stamp.replace(',','.').split(':')
    return sum(float(n)*60**i for i,n in enumerate(reversed(parts)))

def cues(vtt,position,span=30):
    result=[]
    for block in re.split(r'\n[ \t]*\n',vtt.replace('\r','')):
        lines=block.strip().splitlines()
        for i,line in enumerate(lines[:2]):
            match=re.fullmatch(r'([\d:.,]+)\s+-->\s+([\d:.,]+)(?:\s+.*)?',line)
            if not match:continue
            try:start,end=map(seconds,match.groups())
            except ValueError:break
            if start>position or end<=position-span or end<=start:break
            text=html.unescape(re.sub(r'<[^>]*>','',' '.join(lines[i+1:]))).strip()
            if text:result.append(dict(start=start,text=text[:800],current=end>position))
            break
    return result

def recent(item,source,position,index,lookup,fetch,before=None):
    if position is None or not source:return dict(state='waiting')
    details=lookup(item)
    if not details:return dict(state='unavailable')
    sub=track(details,source,index)
    if not sub:return dict(state='missing')
    # History cursors are milliseconds. Always cap a requested page at playback.
    end=position if before is None else min(position,max(0,before)/1000)
    span=30 if before is None else 120
    start=max(0,end-span)
    params=urlencode(dict(StartPositionTicks=int(max(0,start-1)*10_000_000),
                          EndPositionTicks=int((end+1)*10_000_000),CopyTimestamps='true'))
    path='/Videos/'+quote(item,safe='')+'/'+quote(source,safe='')+'/Subtitles/'+str(sub['Index'])+'/Stream.vtt?'+params
    data=fetch(path)
    lines=cues(data,end,span)
    if before is not None:
        for line in lines:line['current']=False
    return dict(state='ready',lines=lines,language=sub.get('Language') or '',
                before=round(start*1000),position=position,track=sub['Index'])
