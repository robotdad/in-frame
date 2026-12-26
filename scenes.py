"""Project just the last thirty seconds of an active, source-matched cut."""
from bisect import bisect_right
from functools import lru_cache
import re

from filmography import handle
from library_data import read
from reviews import decisions

@lru_cache(maxsize=12)
def _load(path,version):
    return read(path)

def _snapshot(path):
    stat=path.stat()
    return _load(path,(stat.st_mtime_ns,stat.st_size,stat.st_ino))

class Scenes:
    def __init__(self,store,directory):
        self.store=store
        self.directory=directory
        self.photos={}

    def update(self,players,rows):
        # Called under the session lock. A broken or absent feed only affects that cut.
        photos={}
        choices=None
        for player in players:
            if player['key'] or player['time'] is None:continue
            session=rows[player['id']]
            item=session['NowPlayingItem']
            key=item['Id']
            source=(session.get('PlayState') or {}).get('MediaSourceId')
            if not source or not re.fullmatch('[0-9a-f]{32}',key):continue
            try:
                path=self.store.root/'scenes'/(key+'.json')
                if not path.is_file():continue
                data=_snapshot(path)
                if choices is None:choices=decisions(self.store.destination)
                result=self.window(data,item,source,player['time'],choices,photos)
                if result:player['scene']=result
            except (OSError,KeyError,ValueError,TypeError,IndexError,AttributeError):
                continue
        self.photos=photos

    def window(self,data,item,source,position,choices,photos):
        cut=data['source']
        key=item['Id']
        length=(item.get('RunTimeTicks') or 0)/10_000_000
        if (data['schema']!=1 or cut['item']!=key or cut['source']!=source or
                not re.fullmatch('[a-f0-9]{64}',data['sha256']) or position>cut['seconds']+3 or
                (length and abs(length-cut['seconds'])>3)):return
        for media in item.get('MediaSources') or []:
            if media.get('Id')==source and media.get('Size') and media['Size']!=cut['size']:return
        record=self.directory.items.get(key,{})
        parent=record.get('series') or key
        cast={**self.directory.items.get(parent,{}).get('cast',{}),**record.get('cast',{})}
        prefix=key+'/'+data['sha256']+'/'
        animation=(data.get('animation') or record.get('animation') or
                   self.directory.items.get(parent,{}).get('animation'))
        assigned={} if animation else dict(data['auto'])
        for group in data['review']:
            pid=choices.get(prefix+group)
            if pid and pid!='skip':assigned[group]=pid
        # Dedupe recurring groups by credited person and never look ahead after a seek.
        latest={}
        second=int(position)
        for group,pid in assigned.items():
            if pid not in cast or not re.fullmatch('[a-f0-9]{32}',pid):continue
            ticks=data['times'][group]
            i=bisect_right(ticks,second)
            if i and second-ticks[i-1]<=30:
                latest[pid]=max(ticks[i-1],latest.get(pid,0))
        if not latest:return
        now,recent=[],[]
        for pid,tick in sorted(latest.items(),key=lambda pair:-pair[1]):
            name,role=cast[pid]
            photo=self.directory.photos.get((pid,parent))
            path=self.store.root/'references'/(pid+'.jpg')
            if not photo and path.is_file() and path.resolve().is_relative_to(self.store.root.resolve()):
                photo='scene-photo/'+handle('scene/'+pid)
                photos[photo]=path
            age=second-tick
            (now if age<4 else recent).append(dict(name=name,role=role,photo=photo,age=age,
                profile=handle(pid) if self.directory.names.get(pid)==name else None))
        return dict(current=handle(parent),now=now,recent=recent)
