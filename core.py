"""Household playback and companion routes."""
import json, os, re, secrets, sqlite3, threading, time
from pathlib import Path
from functools import lru_cache
from urllib.parse import unquote_plus
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from library_data import DATA, read, titles
from filmography import Directory, handle
from subtitles import recent
from reviews import ReviewStore
from scenes import Scenes, Scheduler

HERE=Path(__file__).resolve().parent
BASE=os.environ.get('INFRAME_JELLYFIN','http://127.0.0.1:8096').rstrip('/')

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args): return None

def sessions(rows, user, sources, household=False,describe=None):
    active=[]
    for row in rows:
        item=row.get('NowPlayingItem') or {}
        play=row.get('PlayState') or {}
        if not row.get('UserId') or not row.get('Id') or not item.get('Id'): continue
        if not household and row['UserId']!=user: continue
        source=play.get('MediaSourceId')
        key=sources.get((item['Id'],source))
        ticks=play.get('PositionTicks')
        extra={}
        if not key or ticks is None:
            if describe is None:continue
            key=None
            extra=describe(item)
        active.append(dict(id=row['Id'],device=row.get('DeviceName') or row.get('Client') or 'TV',
            key=key,time=max(0,ticks/10_000_000) if ticks is not None else None,
            paused=bool(play.get('IsPaused')),**extra))
    return active

def dialogue_key(target):
    item,source,_,index=target
    return handle(json.dumps([item,source,index]))

class Library:
    def __init__(self,auth):
        self.auth=auth
        target=os.environ.get('INFRAME_DECISIONS')
        self.reviews=ReviewStore(DATA/'jobs'/'matching',Path(target) if target else None)
        self.movies=[]
        self.sources={}
        self.lock=threading.Lock()
        self.screen_ids={}
        self.active={}
        self.dialogue={}
        self.metadata=lru_cache(maxsize=12)(self.subtitle_metadata)
        self.description=lru_cache(maxsize=256)(self.describe)
        self.portrait=lru_cache(maxsize=256)(self.cast_photo)
        self.until=0
        self.keys=set()
        self.credit_lock=threading.Lock()
        self.credit_check=0
        self.credit_version=self.index_version()
        self.directory=Directory()
        self.scenes=Scenes(self.reviews,self.directory)
        self.scheduler=Scheduler(self.reviews)
        for k in titles():
            cat=read(DATA/f'{k}-catalog.json')
            movie=read(DATA/k/'movie.json')
            if movie['key']!=k or len(cat['sources'])!=1 or not movie['picks']:
                raise ValueError('Invalid index for '+k)
            self.keys.add(k)
            self.directory.attach(cat,movie)
            self.movies.append(movie)
            self.sources[cat['id'],cat['sources'][0]['Id']]=k

    @staticmethod
    def index_version():
        try:stat=(DATA/'credits/index.json').stat()
        except OSError:return None
        return stat.st_mtime_ns,stat.st_size,stat.st_ino

    def refresh_credits(self):
        if time.monotonic()<self.credit_check or not self.credit_lock.acquire(False):return
        try:
            self.credit_check=time.monotonic()+5
            version=self.index_version()
            if version is None or version==self.credit_version:return
            directory=Directory(DATA)
            for movie in self.movies:
                directory.attach(read(DATA/(movie['key']+'-catalog.json')),movie)
            if version==self.index_version():
                with self.lock:
                    self.directory=self.scenes.directory=directory
                    self.credit_version=version
                    self.until=0
        except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError):
            print('Keeping previous cast index until the next refresh.',flush=True)
        finally:self.credit_lock.release()

    def item(self,ident):
        if not self.auth or not re.fullmatch('[a-fA-F0-9]{32}',ident):return {}
        req=Request(BASE+'/Items/'+ident+'?UserId='+self.auth['user'],
                    headers={'X-Emby-Token':self.auth['token']})
        try:
            with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=3) as response:
                data=json.load(response)
            if data.get('Id')==ident:return data
        except (ValueError,OSError):pass
        return {}

    def describe(self,ident):
        item=self.item(ident)
        text=re.sub(r'<[^>]*>',' ',item.get('Overview') or '')
        text=' '.join(text.split())
        if len(text)>520:text=text[:517].rsplit(' ',1)[0]+'…'
        ticks=item.get('RunTimeTicks')
        return dict(overview=text,genres=(item.get('Genres') or [])[:4],
                    minutes=round(ticks/600000000) if isinstance(ticks,(float,int)) and ticks>0 else None)

    def cast_photo(self,pid,image,cached=''):
        if not re.fullmatch(r'[a-f0-9]{32}',pid):return None
        for key in (pid,cached):
            if not re.fullmatch(r'[a-f0-9]{32}',key):continue
            file=DATA/'jobs'/'matching'/'references'/(key+'.jpg')
            try:
                if file.is_file() and file.resolve().is_relative_to(DATA.resolve()):
                    return file.read_bytes(),'image/jpeg','private, max-age=600'
            except OSError:pass
        urls=[]
        if self.auth:
            urls.append(Request(BASE+'/Items/'+pid+'/Images/Primary?maxWidth=240&maxHeight=320&format=Jpg',
                                headers={'X-Emby-Token':self.auth['token']}))
        # Only use a fixed provider origin and an indexed filename. No credentials or scene data.
        if re.fullmatch(r'/[A-Za-z0-9_-]+\.jpg',image):
            urls.append(Request('https://image.tmdb.org/t/p/w185'+image))
        for request in urls:
            try:
                with build_opener(ProxyHandler({}),NoRedirect()).open(request,timeout=4) as response:
                    raw=response.read(2_000_001)
                if len(raw)<=2_000_000 and raw.startswith(b'\xff\xd8') and raw.endswith(b'\xff\xd9'):
                    return raw,'image/jpeg','private, max-age=600'
            except OSError:continue
        return None

    def playing_cast(self,token):
        with self.lock:
            item=self.active.get(token)
        if item is None:return None
        return self.directory.playing_cast(item,self.item)

    def subtitle_metadata(self,item):
        data=self.item(item)
        if not data:raise ValueError('No metadata')
        return data

    def fetch_vtt(self,path):
        req=Request(BASE+path,headers={'X-Emby-Token':self.auth['token']})
        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=9) as response:
            return response.read(2_000_000).decode('utf-8-sig')

    def captions(self,screen,before=None):
        self.status()
        with self.lock:
            target=self.dialogue.get(screen)
        if not target:return dict(state='ended')
        try:
            result=recent(*target,self.metadata,self.fetch_vtt,before)
        except (OSError,ValueError,KeyError):
            return dict(state='unavailable')
        with self.lock:
            now=self.dialogue.get(screen)
        if not now or now[:2]!=target[:2]:return dict(state='ended')
        if now[3]!=target[3] or (target[2] is not None and (now[2] is None or now[2]<target[2])):
            return dict(state='waiting')
        result['cut']=dialogue_key(target)
        return result

    def watch(self):
        next_added=0
        running=False
        while True:
            try:self.reviews.finalize()
            except (OSError,ValueError,TypeError,KeyError):
                print('Review dismissal retry',flush=True)
            try:
                self.refresh_credits()
                queue=self.scheduler
                queue.configure(self.directory)
                if queue.digest:
                    if not running:queue.reset_live()
                    running=True
                    queue.reconcile(k for k,s in self.sources)
                    if self.status()['state']=='unreachable':queue.reset_live()
                    if time.monotonic()>=next_added:
                        req=Request(BASE+'/Items?Recursive=true&IncludeItemTypes=Movie,Episode'
                            '&SortBy=DateCreated&SortOrder=Descending&EnableImages=false'
                            '&EnableUserData=false&Limit=150&UserId='+self.auth['user'],
                            headers={'X-Emby-Token':self.auth['token']})
                        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=6) as response:
                            queue.arrivals(json.load(response)['Items'])
                        next_added=time.monotonic()+180
                else:running=False
            except Exception as exc:
                print('Queue watcher retry',type(exc).__name__,flush=True)
            time.sleep(12)

    def status(self):
        if not self.auth: return dict(state='offline',players=[])
        with self.lock:
            if time.monotonic()>=self.until:
                req=Request(BASE+'/Sessions',headers={'X-Emby-Token':self.auth['token']})
                active={}
                def describe(item):
                    info=self.directory.playing(item)
                    active[info['program']]={k:item[k] for k in ('Id','SeriesId','Type','People') if k in item}
                    return info
                try:
                    with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=4) as response:
                        rows=json.load(response)
                        players=sessions(rows,self.auth['user'],self.sources,
                                         self.auth.get('household',False),describe)
                    by_id={r['Id']:r for r in rows if r.get('Id')}
                    self.scenes.update(players,by_id)
                    try:self.scheduler.observe(players,by_id)
                    except Exception as exc:print('Scheduler unavailable',type(exc).__name__,flush=True)
                    dialogue={}
                    # Only expose per-process opaque screen handles to the phone.
                    for player in players:
                        row=by_id[player['id']]
                        play=row.get('PlayState') or {}
                        player['id']=self.screen_ids.setdefault(player['id'],secrets.token_urlsafe(12))
                        dialogue[player['id']]=(row['NowPlayingItem']['Id'],play.get('MediaSourceId'),
                                                player['time'],play.get('SubtitleStreamIndex'))
                        player['dialogue']=dialogue_key(dialogue[player['id']])
                    self.dialogue=dialogue
                    self.last=dict(state='ready',players=players)
                    self.active=active
                except (ValueError,OSError,KeyError):
                    self.scenes.photos={}
                    self.active={}
                    self.dialogue={}
                    self.last=dict(state='unreachable',players=[])
                self.until=time.monotonic()+.8
            return self.last

def resource(lib,name,settings=None):
    if name in ('settings','status') or name.startswith('search?q='):
        lib.refresh_credits()
    mime='application/json'
    cache='no-store'
    if name=='':
        body=(HERE/'index.html').read_bytes()
        mime='text/html; charset=utf-8'
    elif name=='app-icon.png':
        import base64
        body=base64.b64decode(TOUCH_ICON)
        mime='image/png'
        cache='public, max-age=86400'
    elif name=='movies':
        body=json.dumps([{k:f[k] for k in ('key','title','year','duration','last','picks')}
                         for f in lib.movies]).encode()
    elif name.startswith('timeline/') and name[9:] in lib.keys:
        film=next(f for f in lib.movies if f['key']==name[9:])
        body=json.dumps(dict(people=film['people'],hits=film['hits'])).encode()
    elif name=='status':
        body=json.dumps(lib.status()).encode()
    elif match:=re.fullmatch(r'dialogue/([A-Za-z0-9_-]{16})(?:/before/([0-9]{1,12}))?',name):
        screen,cursor=match.groups()
        body=json.dumps(lib.captions(screen,int(cursor) if cursor else None)).encode()
    elif name=='settings':
        body=json.dumps(dict(lib.directory.settings,**(settings or {}))).encode()
    elif name=='reviews' or name.startswith('reviews/'):
        if settings and settings.get('hosted') and not (settings.get('owner') or settings.get('lan')):return None
        return lib.reviews.get(name)
    elif name.startswith('search?q='):
        body=json.dumps(lib.directory.search(unquote_plus(name[9:409]))).encode()
    elif re.fullmatch(r'cast-photo/[a-f0-9]{20}',name):
        directory=lib.directory
        pid=directory.person_ids.get(name.split('/')[1])
        if not pid:return None
        extra=directory.fallback.get(pid,{})
        return lib.portrait(pid,extra.get('image',''),extra.get('cached',''))
    elif re.fullmatch(r'(person|cast|playing)/[a-f0-9]{20}',name):
        route,token=name.split('/')
        directory=lib.directory
        if route=='playing':result=lib.playing_cast(token)
        else:
            allowed=not settings or not settings.get('hosted') or settings.get('owner') or settings.get('lan')
            stills=lib.reviews.stills() if allowed else {}
            if route=='cast':
                result=directory.cast(token,stills)
                if result:
                    ident=directory.title_ids[token]
                    result.update(lib.description(ident))
            else:
                scheduler=getattr(lib,'scheduler',None)
                extras=scheduler.profiles if scheduler else {}
                result=directory.person(token,stills,extras)
                if result:
                    pid=directory.person_ids[token]
                    saved=directory.profiles.get(pid) or {}
                    if scheduler and not (saved.get('name')==result['name'] and saved.get('credits')):
                        try:result['pending']=scheduler.request_profile(pid)
                        except (OSError,sqlite3.Error):pass
                    result['bio']=lib.description(pid)['overview']
                    if not result['bio'] and directory.fallback.get(pid,{}).get('bio'):
                        result['bio']=directory.fallback[pid]['bio'][:520]
                        result['bioSource']='TMDB via Seerr'
        if result is None:
            return None
        body=json.dumps(result).encode()
    elif name.startswith('scene-photo/'):
        photo=lib.scenes.photos.get(name)
        if not photo:return None
        try:body=photo.read_bytes()
        except OSError:return None
        mime='image/jpeg'
    elif name in lib.directory.images:
        body=lib.directory.images[name].read_bytes()
        mime='image/jpeg'
        cache='private, max-age=600'
    elif (re.fullmatch(r'[a-z0-9_-]+/(frames/\d{1,6}|face\d{1,4})\.jpg',name)
          and name.split('/')[0] in lib.keys and (DATA/name).is_file()):
        body=(DATA/name).read_bytes()
        mime='image/jpeg'
        cache='private, max-age=600'
    else:
        return None
    return body,mime,cache

# 180px home-screen rendering of docs/assets/in-frame.svg, inside the signed app bundle.
TOUCH_ICON=(
    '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'
    'AABJRU5ErkJggg=='
)
