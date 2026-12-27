"""Private, optional review feed. Only the local producer sees raw match records."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import threading
import time

from filmography import handle
from library_data import read

_lock=threading.Lock()
UNDO_SECONDS=30

@contextmanager
def exclusive(folder):
    """Serialize browser submissions, offline imports and producer refreshes."""
    with _lock, (folder/'decisions.lock').open('a+b') as stream:
        if os.name=='nt':
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            fcntl.flock(stream,fcntl.LOCK_EX)
        yield  # Closing the file releases the lock, including on exceptions.

def decisions(folder):
    path=folder/'decisions.json'
    return read(path) if path.is_file() else {}

def publish(path,value):
    tmp=path.with_suffix('.json.part')
    tmp.write_text(json.dumps(value,separators=(',',':')),encoding='utf8')
    tmp.replace(path)

class ReviewStore:
    def __init__(self,root,destination=None):
        self.root=root
        self.destination=destination or root
        self.holds=self.destination/'dismissals.json'
        self.feed=root/'queue-feed.json'
        self.version=None
        self.photos={}
        self.gallery={}
        self.titles={}
        self.after_save=None

    def refresh(self):
        stat=self.feed.stat()
        version=stat.st_mtime_ns,stat.st_size,stat.st_ino
        if version==self.version:return
        photos={}
        titles={}
        def photo(path):
            if not re.fullmatch(r'(?:references/[a-f0-9]{32}|samples/[a-f0-9]{32}/\d+-\d+)\.jpg',path):
                return None
            token=handle(path)
            photos[token]=self.root/path
            return 'reviews/photo/'+token
        feed=read(self.feed)
        gallery={}
        for row in feed.get('gallery',[]):
            item,pid,src,method=(row.get(k,'') for k in ('item','person','src','method'))
            if not all(isinstance(v,str) for v in (item,pid,src,method)):continue
            if not re.fullmatch('[a-f0-9]{32}',item) or not re.fullmatch('[a-f0-9]{32}',pid):continue
            if method not in ('approved','auto','curated'):continue
            if not src.startswith('references/' if method=='curated' else f'samples/{item}/'):continue
            url=photo(src)
            if url:gallery[pid,item]=(url,method)
        for section in feed['titles']:
            key=section['key']
            people={handle(pid):pid for pid in section['cast']}
            animation=section.get('animation') is True
            roles=section.get('roles') or {}
            cast=[dict(id=token,name=section['cast'][pid],role=roles.get(pid,''),
                       photo=photo('references/'+pid+'.jpg')
                       if not animation and pid in section['portraits'] else None) for token,pid in people.items()]
            looks=section.get('looks') or {}
            pending_refs={card['ref'] for card in section['cards']}
            for person in cast:
                look=looks.get(people[person['id']]) if isinstance(looks,dict) else None
                if not isinstance(look,dict):continue
                ref,src,method=look.get('ref'),look.get('src'),look.get('method')
                if method not in ('approved','auto') or (animation and method!='approved'):continue
                if not isinstance(ref,str) or not re.fullmatch(r'[a-f0-9]{32}/[a-f0-9]{64}/[0-9]+',ref):continue
                source,_,group=ref.split('/')
                if not isinstance(src,str) or not src.startswith(f'samples/{source}/{group}-'):continue
                if ref in pending_refs:continue
                url=photo(src)
                if url:person['look']=dict(src=url,method=method,otherEpisode=source!=key)
            cards={}
            for row in section['cards']:
                ref=row['ref']
                if not re.fullmatch(r'[a-f0-9]{32}/[a-f0-9]{64}/\d+',ref) or ref.split('/')[0]!=key:
                    raise ValueError('Invalid review reference')
                token=handle(ref)
                pics=[dict(src=photo(p['src']),time=p['time']) for p in row['pics']]
                candidate=row['person']
                cards[token]=(ref,dict(id=token,pics=pics,count=row['count'],reasons=row['reasons'],
                                       person=handle(candidate) if not animation and candidate in section['cast'] else None))
            token=handle('review/'+key)
            summary=dict(id=token,title=section['title'],detail=section['detail'],item=section['item'],
                         animation=animation)
            titles[token]=(summary,cards,cast,people)
        self.titles,self.photos,self.gallery,self.version=titles,photos,gallery,version

    def stills(self):
        if not self.feed.is_file():return {}
        try:
            with _lock:
                self.refresh()
                return self.gallery
        except (OSError,ValueError,TypeError,KeyError):return {}

    def pending_dismissals(self):
        return read(self.holds) if self.holds.is_file() else {}

    def finalize(self):
        # The decision mirror is append-only. A reversible dismissal must never
        # reach it until the deadline. The watcher also drains holds after restart.
        if not self.pending_dismissals():return
        with exclusive(self.destination):
            pending=self.pending_dismissals()
            now=time.time()
            expired=[ref for ref,hold in pending.items() if hold['until']<=now]
            if not expired:return
            done=decisions(self.destination)
            for ref in expired:
                done.setdefault(ref,'skip')
                del pending[ref]
            publish(self.destination/'decisions.json',done)
            publish(self.holds,pending)
        self.notify()

    def get(self,path):
        if not self.feed.is_file() or not self.destination.is_dir():return None
        try:
            with _lock:
                self.refresh()
                if path.startswith('reviews/photo/'):
                    file=self.photos.get(path[14:])
                    if not file or not file.resolve().is_relative_to(self.root.resolve()):return None
                    return file.read_bytes(),'image/jpeg','no-store'
                done=decisions(self.destination).keys() | self.pending_dismissals().keys()
                if path=='reviews':
                    data=[]
                    for summary,cards,_,_ in self.titles.values():
                        pending=[card for ref,card in cards.values() if ref not in done]
                        if pending:
                            examples=[dict(id=c['id'],suggested=bool(c['person']),
                                           src=next((p['src'] for p in c['pics'] if p['src']),None))
                                      for c in pending]
                            data.append(dict(summary,count=len(pending),examples=examples))
                elif path[8:] in self.titles:
                    summary,cards,cast,_=self.titles[path[8:]]
                    data=dict(summary,cast=cast,cards=[card for ref,card in cards.values() if ref not in done])
                else:return None
                return json.dumps(data).encode(),'application/json','no-store'
        except (OSError,ValueError,TypeError,KeyError):
            return None

    def submit(self,body):
        if not self.feed.is_file() or not self.destination.is_dir():return 404
        try:
            entry=json.loads(body)
            if not isinstance(entry,dict) or not all(isinstance(v,str) for v in entry.values()):return 400
            action=entry.get('person')
            fields={'title','card','person'}
            if action in ('dismiss','undo'):
                fields.add('nonce')
                if not re.fullmatch('[0-9a-f]{32}',entry.get('nonce','')):return 400
            if set(entry)!=fields:return 400
        except (ValueError,RecursionError):return 400
        try:
            with exclusive(self.destination):
                self.refresh()
                title=self.titles.get(entry['title'])
                if not title or entry['card'] not in title[1]:return 409
                _,cards,_,people=title
                ref,_=cards[entry['card']]
                done=decisions(self.destination)
                if ref in done:return 409
                pending=self.pending_dismissals()
                hold=pending.get(ref)
                if action=='undo':
                    if not hold or hold['nonce']!=entry['nonce'] or time.time()>=hold['until']:return 409
                    del pending[ref]
                    publish(self.holds,pending)
                    return 200
                if hold:return 409
                if action=='dismiss':
                    pending[ref]=dict(nonce=entry['nonce'],until=time.time()+UNDO_SECONDS)
                    publish(self.holds,pending)
                    return 200
                pid='skip' if action=='skip' else people.get(action)
                if not pid:return 400
                done[ref]=pid
                publish(self.destination/'decisions.json',done)
        except (OSError,ValueError,TypeError,KeyError):return 503
        self.notify()
        return 200

    def notify(self):
        if self.after_save:
            try:self.after_save()
            except Exception:
                # The durable choice remains valid. The next producer run retries projection.
                print('Saved review. Assignment refresh pending.',flush=True)
