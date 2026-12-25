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

def cues(vtt,position):
    result=[]
    for block in re.split(r'\n[ \t]*\n',vtt.replace('\r','')):
        lines=block.strip().splitlines()
        for i,line in enumerate(lines[:2]):
            match=re.fullmatch(r'([\d:.,]+)\s+-->\s+([\d:.,]+)(?:\s+.*)?',line)
            if not match:continue
            try:start,end=map(seconds,match.groups())
            except ValueError:break
            if start>position or end<=position-30 or end<=start:break
            text=html.unescape(re.sub(r'<[^>]*>','',' '.join(lines[i+1:]))).strip()
            if text:result.append(dict(start=start,text=text[:800],current=end>position))
            break
    return result[-24:]

def recent(item,source,position,index,lookup,fetch):
    if position is None or not source:return dict(state='waiting')
    details=lookup(item)
    if not details:return dict(state='unavailable')
    sub=track(details,source,index)
    if not sub:return dict(state='missing')
    params=urlencode(dict(StartPositionTicks=int(max(0,position-31)*10_000_000),
                          EndPositionTicks=int((position+1)*10_000_000),CopyTimestamps='true'))
    path='/Videos/'+quote(item,safe='')+'/'+quote(source,safe='')+'/Subtitles/'+str(sub['Index'])+'/Stream.vtt?'+params
    data=fetch(path)
    return dict(state='ready',lines=cues(data,position),language=sub.get('Language') or '')
