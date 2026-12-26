"""Household playback and companion routes."""
import json, os, re, secrets, sqlite3, threading, time
from pathlib import Path
from functools import lru_cache
from urllib.parse import unquote_plus
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from library_data import DATA, read, titles
from filmography import Directory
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

    def captions(self,screen):
        self.status()
        with self.lock:
            target=self.dialogue.get(screen)
        if not target:return dict(state='ended')
        try:
            result=recent(*target,self.metadata,self.fetch_vtt)
        except (OSError,ValueError,KeyError):
            return dict(state='unavailable')
        with self.lock:
            now=self.dialogue.get(screen)
        if not now or now[:2]!=target[:2]:return dict(state='ended')
        return result

    def watch(self):
        next_added=0
        running=False
        while True:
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
    elif name=='movies':
        body=json.dumps([{k:f[k] for k in ('key','title','year','duration','last','picks')}
                         for f in lib.movies]).encode()
    elif name.startswith('timeline/') and name[9:] in lib.keys:
        film=next(f for f in lib.movies if f['key']==name[9:])
        body=json.dumps(dict(people=film['people'],hits=film['hits'])).encode()
    elif name=='status':
        body=json.dumps(lib.status()).encode()
    elif re.fullmatch(r'dialogue/[A-Za-z0-9_-]{16}',name):
        body=json.dumps(lib.captions(name.split('/')[1])).encode()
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
