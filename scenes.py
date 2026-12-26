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
            player['scan']='Ready' if player['key'] else 'Waiting'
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
                if not valid_cut(data,item,source,player['time']):continue
                if choices is None:choices=decisions(self.store.destination)
                result=self.window(data,item,source,player['time'],choices,photos)
                player['scan']='Ready'
                if result:player['scene']=result
            except (OSError,KeyError,ValueError,TypeError,IndexError,AttributeError):
                continue
        self.photos=photos

    def window(self,data,item,source,position,choices,photos):
        key=item['Id']
        if not valid_cut(data,item,source,position):return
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

def valid_cut(data,item,source,position=0):
    cut=data['source']
    length=(item.get('RunTimeTicks') or 0)/10_000_000
    if (data['schema']!=1 or cut['item']!=item['Id'] or cut['source']!=source or
            not re.fullmatch('[a-f0-9]{64}',data['sha256']) or position>cut['seconds']+3 or
            (length and abs(length-cut['seconds'])>3)):return False
    return all(m.get('Id')!=source or not m.get('Size') or m['Size']==cut['size']
               for m in item.get('MediaSources') or [])

# The scheduler runs beside the timeline reader. It never opens a media file.
import hashlib
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager

def identifier(value):
    return isinstance(value,str) and bool(re.fullmatch('[a-f0-9]{32}',value))

class Scheduler:
    def __init__(self,store):
        self.store=store
        self.path=store.destination/'scheduler-v1.sqlite'
        self.lock=threading.RLock()
        self.digest=''
        self.profiles={}
        self.version=None
        self.scanned=None
        self.active={}
        self.index=None

    @contextmanager
    def db(self):
        with self.lock:
            conn=sqlite3.connect(self.path,timeout=2)
            try:
                with conn:yield conn
            finally:conn.close()

    def configure(self,directory):
        # Opt in via a trusted data import. No scheduler writes on plain installs.
        if not self.store.feed.is_file():
            self.digest=''
            return
        s=self.store.feed.stat()
        version=(s.st_mtime_ns,s.st_size,s.st_ino)
        if self.version==version and self.index is directory:return
        feed=read(self.store.feed)
        options=feed.get('scheduler') or {}
        digest=options.get('workerSha256','')
        if not re.fullmatch('[a-f0-9]{64}',digest):
            self.digest=''
            self.version,self.index=version,directory
            return
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs(
                item TEXT PRIMARY KEY, source TEXT DEFAULT '', rank INTEGER, seq INTEGER,
                live REAL DEFAULT 0, lease TEXT DEFAULT '', expires REAL DEFAULT 0,
                ready INTEGER DEFAULT 0)""")
            db.execute('CREATE TABLE IF NOT EXISTS people(id TEXT PRIMARY KEY, requested REAL)')
            if self.index is not directory:
                preferred={k:n for n,k in enumerate(options.get('priority',[])) if identifier(k)}
                baseline=not db.execute('SELECT 1 FROM jobs LIMIT 1').fetchone()
                db.executemany('INSERT OR IGNORE INTO jobs(item,rank,seq) VALUES(?,?,?)',
                    ((k,(2 if k in preferred else 3) if baseline else 1,preferred.get(k,n))
                     for n,(k,v) in enumerate(directory.items.items())
                     if v.get('kind') in ('Movie','Episode') and identifier(k)))
            profiles=options.get('profiles',{})
            db.executemany('DELETE FROM people WHERE id=?',((p,) for p in profiles))
        self.profiles=profiles
        self.version,self.index=version,directory
        self.digest=digest

    def reconcile(self,previews):
        folder=self.store.root/'scenes'
        version=folder.stat().st_mtime_ns if folder.is_dir() else 0
        if version==self.scanned:return
        ready={p.stem for p in folder.glob('*.json') if identifier(p.stem)} | set(previews)
        with self.db() as db:
            known={r[0] for r in db.execute('SELECT item FROM jobs WHERE ready=1')}
            db.executemany("UPDATE jobs SET ready=1,lease='',expires=0 WHERE item=?",((k,) for k in ready-known))
            db.executemany("UPDATE jobs SET ready=0 WHERE item=?",((k,) for k in known-ready))
        self.scanned=version

    def arrivals(self,items):
        with self.db() as db:
            for row in items:
                k=row['Id']
                if not identifier(k) or row.get('Type') not in ('Movie','Episode'):continue
                # The initial library snapshot is the baseline. Keep subsequent arrivals
                # in discovery order, including a title first seen during playback.
                db.execute("""INSERT INTO jobs(item,rank,seq) VALUES(?,1,?)
                    ON CONFLICT(item) DO UPDATE SET rank=1,seq=excluded.seq
                    WHERE rank=0""",(k,time.time()))

    def observe(self,players,by_id):
        if not self.digest:return
        now=time.time()
        with self.db() as db:
            playing={}
            for p in players:
                row=by_id[p['id']]
                item=row['NowPlayingItem']
                k=item['Id']
                src=(row.get('PlayState') or {}).get('MediaSourceId')
                if not identifier(k) or item.get('Type') not in ('Episode','Movie'):continue
                if not identifier(src):src=''
                if p['scan']=='Ready':continue
                if not p['paused'] and k not in playing:
                    playing[k]=src
                job=db.execute('SELECT source,expires,ready FROM jobs WHERE item=?',(k,)).fetchone()
                if job and job[1]>now and (not src or job[0]==src):
                    p['scan']='Processing'
                if p['paused']:continue
                if job and job[2]:
                    # A different cut must never inherit an old timeline or overwrite its approvals.
                    continue
                if not job:
                    db.execute('INSERT INTO jobs(item,source,rank,seq,live) VALUES(?,?,0,?,?)',(k,src,now,now))
                elif self.active.get(k)!=src:
                    db.execute('UPDATE jobs SET live=?,source=? WHERE item=?',
                               (now,job[0] if job[1]>now else src,k))
            for k in self.active.keys()-playing.keys():
                db.execute('UPDATE jobs SET live=0 WHERE item=?',(k,))
            self.active=playing

    def reset_live(self):
        with self.db() as db:
            db.execute('UPDATE jobs SET live=0 WHERE live!=0')
            self.active={}

    def request_profile(self,pid):
        if not self.digest or not identifier(pid) or pid in self.profiles:return False
        with self.db() as db:
            if db.execute('SELECT count(*) FROM people').fetchone()[0]>=100:return False
            db.execute('INSERT OR IGNORE INTO people VALUES(?,?)',(pid,time.time()))
        return True

    def authorized(self,secret):
        return bool(self.digest and re.fullmatch('[0-9a-f]{64}',secret)
                    and secrets.compare_digest(hashlib.sha256(secret.encode()).hexdigest(),self.digest))

    def work(self,data):
        op=data.get('op')
        now=time.time()
        with self.db() as db:
            if op=='list':
                offset=data.get('offset',0)
                if not isinstance(offset,int) or not 0<=offset<=10000000:raise ValueError()
                # A job with active viewers stays ahead of arrivals. Ties go to
                # the longest waiting title, independently of the session list order.
                rows=db.execute("""SELECT item,source,live,rank FROM jobs
                    WHERE ready=0 AND expires<=?
                    ORDER BY live=0,live,rank,seq,rowid LIMIT 512 OFFSET ?""",(now,offset))
                return dict(jobs=[dict(item=k,source=s,priority='live' if t else
                    'added' if rank<=1 else 'recent' if rank==2 else 'backlog') for k,s,t,rank in rows],
                    people=[r[0] for r in db.execute('SELECT id FROM people ORDER BY requested LIMIT 8')])
            k=data.get('item')
            if not identifier(k):raise ValueError()
            if op=='claim':
                source=data.get('source')
                if not identifier(source):raise ValueError()
                lease=secrets.token_hex(16)
                changed=db.execute("""UPDATE jobs SET lease=?,expires=?,source=?
                    WHERE item=? AND ready=0 AND expires<=? AND (source='' OR source=?)""",
                    (lease,now+120,source,k,now,source))
                return dict(lease=lease if changed.rowcount else None)
            lease=data.get('lease')
            if op not in ('renew','release','submitted') or not identifier(lease):raise ValueError()
            expiry={'renew':now+120,'submitted':now+600,'release':0}[op]
            changed=db.execute('UPDATE jobs SET lease=?,expires=? WHERE item=? AND lease=? AND expires>?',
                              (lease if op=='renew' else '',expiry,k,lease,now))
            return dict(ok=bool(changed.rowcount))
