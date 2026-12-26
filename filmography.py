"""Read-only projection of the library snapshot. Never contacts a provider."""
from collections import defaultdict
from hashlib import sha256
import re
import unicodedata
from library_data import DATA, read

def key(text):
    return ''.join(c for c in unicodedata.normalize('NFKD',text.casefold()) if c.isalnum())

def handle(value):
    return sha256(value.encode()).hexdigest()[:20]

def optional(path):
    return read(path) if path.is_file() else {}

class Directory:
    def __init__(self,root=DATA):
        settings=optional(root/'settings.json')
        folder=root/'credits'
        items=optional(folder/'index.json')
        self.items=items
        self.profiles=optional(folder/'profiles.json')
        self.settings=dict(libraryName=settings.get('libraryName') or 'My library',
                           seerrUrl=settings.get('seerrUrl') or '',search=bool(items))
        self.films={}
        self.names={}
        self.person_ids={}
        self.fallback={}
        self.billing=defaultdict(dict)
        self.roles=defaultdict(dict)
        self.by_provider={}
        self.by_title={}
        self.parents={}
        self.episodes=defaultdict(list)
        self.images={}
        self.photos={}
        self.labels={}
        for ident,i in items.items():
            if i['kind']=='Episode':
                self.parents[ident]=i.get('series')
                self.episodes[i.get('series')].append(ident)
                continue
            kind='movie' if i['kind']=='Movie' else 'tv'
            self.films[ident]=dict(title=i['title'],year=i.get('year'),kind=kind)
            self.labels[ident]=key(i['title'])
            if i.get('tmdb'):
                self.by_provider[kind,str(i['tmdb'])]=ident
            else:
                self.by_title[kind,key(i['title']),i.get('year')]=ident
        self.title_ids={handle(ident):ident for ident in self.films}
        # Prefer the series role to a guest role. Keep each series once.
        for ident in sorted(items,key=lambda k:k in self.parents):
            parent=self.parents.get(ident,ident)
            if parent not in self.films:continue
            for pid,(name,role) in items[ident]['cast'].items():
                self.billing[parent].setdefault(pid,None)
                extra=items[ident].get('fallback',{}).get(pid)
                if extra and extra.get('provider','').isdigit():
                    self.fallback.setdefault(pid,{}).update({k:v for k,v in extra.items() if isinstance(v,str) and v})
                self.names[pid]=name
                if not self.roles[pid].get(parent):
                    self.roles[pid][parent]=role
        for pid,name in self.names.items():
            self.person_ids[handle(pid)]=pid
        self.name_keys={p:key(name) for p,name in self.names.items()}
        for row in optional(folder/'portraits.json').get('approved',[]):
            pid,ident=row['person'],row['item']
            if pid not in self.names or ident not in self.films:continue
            if not re.fullmatch('[a-f0-9]{32}',pid) or not re.fullmatch('[a-f0-9]{32}',ident):continue
            path=folder/'portraits'/f'{pid}-{ident}.jpg'
            if path.is_file():
                route='portrait/'+handle(pid+ident)+'.jpg'
                self.images[route]=path
                self.photos[pid,ident]=route

    def attach(self,cat,movie):
        cast={c['Name']:c['Id'] for c in cat['cast']}
        ident=self.parents.get(cat['id'],cat['id'])
        if ident not in self.films:return
        for group,person in movie['people'].items():
            pid=cast.get(person['name'])
            if not pid:continue
            self.names[pid]=person['name']
            self.person_ids[handle(pid)]=pid
            self.roles[pid][ident]=person['role']
            person['profile']=handle(pid)
            person['current']=handle(ident)
            self.photos[pid,ident]=movie['key']+'/face'+group+'.jpg'

    def playing(self,item):
        """Compact live display data, without paths, user IDs or playback URLs."""
        ident=item['Id']
        record=self.items.get(ident,{})
        kind=item.get('Type') or record.get('kind')
        name=item.get('Name') or record.get('title') or 'Now playing'
        series=self.items.get(item.get('SeriesId') or record.get('series'),{})
        if kind=='Episode':
            title=item.get('SeriesName') or series.get('title') or 'TV episode'
            season=item.get('ParentIndexNumber',record.get('season'))
            episode=item.get('IndexNumber',record.get('episode'))
            code=(f'S{season:02}' if isinstance(season,int) else '')+(f'E{episode:02}' if isinstance(episode,int) else '')
            subtitle=' · '.join(filter(None,[code,name]))
        else:
            title=name
            year=item.get('ProductionYear') or record.get('year')
            subtitle=' · '.join(str(s) for s in [kind,year] if s)
        duration=(item.get('RunTimeTicks') or 0)/10_000_000
        return dict(program=handle('playing/'+ident),title=title,subtitle=subtitle,duration=duration or None)

    def playing_cast(self,item,lookup):
        """Episode and series credits stay distinct. Never pull other episodes' guests."""
        ident=item['Id']
        record=self.items.get(ident,{})
        extra={}
        if not record.get('cast') and not item.get('People'):
            extra=lookup(ident)
        parent=item.get('SeriesId') or record.get('series') or extra.get('SeriesId')
        episode=(item.get('Type') or record.get('kind') or extra.get('Type'))=='Episode'
        seen=set()
        def people(i,*live):
            cast=self.items.get(i,{}).get('cast',{}).copy()
            for row in live:
                for p in row.get('People') or []:
                    if p.get('Type') in ('Actor','GuestStar') and p.get('Name'):
                        pid=p.get('Id') or 'name/'+p['Name']
                        if pid not in cast or p.get('Role'):
                            cast[pid]=(p['Name'],p.get('Role') or '')
            result=[]
            for pid,(name,role) in cast.items():
                if pid in seen:continue
                seen.add(pid)
                result.append(dict(name=name,role=role,
                    profile=handle(pid) if self.names.get(pid)==name else None,
                    photo=self.photos.get((pid,i)) if not episode else None))
            return result
        primary=people(ident,extra,item)
        regulars=[]
        if episode and parent:
            series={} if self.items.get(parent,{}).get('cast') else lookup(parent)
            regulars=people(parent,series)
        return dict(episode=episode,people=primary,regulars=regulars,current=handle(parent or ident))

    def search(self,text):
        query=key(text[:100])
        if len(query)<2:return []
        def rank(label):
            return (label!=query,not label.startswith(query),len(label),label)
        results=[]
        for pid,label in self.name_keys.items():
            if query in label:
                results.append((rank(label),dict(name=self.names[pid],profile=handle(pid))))
        for ident,label in self.labels.items():
            if query in label:
                results.append((rank(label),dict(**self.films[ident],item=handle(ident))))
        return [row for _,row in sorted(results,key=lambda r:r[0])[:30]]

    def still(self,pid,ident,stills):
        if (pid,ident) in stills:return stills[pid,ident]
        if (pid,ident) in self.photos:return self.photos[pid,ident],None
        if not stills:return None,None
        choices=(stills[pid,k] for k in self.episodes.get(ident,()) if (pid,k) in stills)
        return max(choices,key=lambda p:p[1]=='approved',default=(None,None))

    def cast(self,token,stills=None):
        ident=self.title_ids.get(token)
        if not ident:return None
        rows=[]
        for pid in self.billing[ident]:
            photo,method=self.still(pid,ident,stills or {})
            rows.append(dict(name=self.names[pid],role=self.roles[pid][ident],profile=handle(pid),
                             photo=photo or 'cast-photo/'+handle(pid),method=method))
        return dict(**self.films[ident],people=rows)

    def person(self,token,stills=None,extras=None):
        pid=self.person_ids.get(token)
        if not pid:return None
        info=self.profiles.get(pid,{})
        if info.get('name')!=self.names[pid]:info={}
        supplemental=(extras or {}).get(pid,{})
        if not info.get('credits') and supplemental.get('name')==self.names[pid]:
            info=dict(info,credits=supplemental.get('credits',[]))
        roles=self.roles[pid]
        local={}
        more=[]
        for row in info.get('credits',[]):
            kind=row['kind']
            ident=self.by_provider.get((kind,str(row['tmdb'])))
            if ident is None:
                ident=self.by_title.get((kind,key(row['title']),row['year']))
            if ident:
                local[ident]=roles.get(ident) or row['role']
            elif not row.get('available') and str(row['tmdb']).isdigit():
                more.append({k:row[k] for k in ('title','kind','role','year','tmdb')})
        for ident in sorted(roles,key=lambda i:self.films[i]['year'] or 0,reverse=True):
            local.setdefault(ident,roles[ident])
        films=[dict(**self.films[i],role=role,item=handle(i),photo=self.photos.get((pid,i)))
               for i,role in local.items()]
        dated=[]
        for film,i in zip(films,local):
            film['photo'],film['method']=self.still(pid,i,stills or {})
            if not film['photo']:continue
            if film['kind']=='movie' or (pid,i) in self.photos:
                dated.append(film)
            else:
                years={}
                for ep in self.episodes[i]:
                    year=self.items[ep].get('year')
                    if not year or (pid,ep) not in (stills or {}):continue
                    url,method=stills[pid,ep]
                    if year not in years or method=='approved':
                        years[year]=dict(film,year=year,photo=url,method=method)
                dated.extend(years.values())
        return dict(name=self.names[pid],local=films,more=more,wiki=info.get('wiki'),
                    dated=dated,photo='cast-photo/'+token)
