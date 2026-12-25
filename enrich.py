"""Optional external metadata for reviewed cast. No credentials sent to Wikipedia."""
import re, time, unicodedata, os
from urllib.parse import quote
from datetime import date
from credits import jelly,get,save
from library_data import DATA, read,titles

def norm(value):
    return re.sub('[^a-z0-9]','',unicodedata.normalize('NFKD',value or '').lower())

def wiki(name,born):
    for title in [name,name+' (actor)',name+' (actress)']:
        try:
            d=get('https://en.wikipedia.org/api/rest_v1/page/summary/'+quote(title.replace(' ','_'),safe='()'),
                  {'User-Agent':'InFrame/0.2 (local personal cinema companion; interactive film credits)'})
        except OSError as e:
            if getattr(e,'code',0) in (403,429):raise
            continue
        intro=d.get('extract') or ''
        if d.get('type')!='standard' or not re.search(r'\b(actor|actress|comedian|performer|acting)\b',intro,re.I):continue
        if norm(d['title'].split(' (')[0])!=norm(name):continue
        if born and re.search(r'\b(?:19|20)\d{2}\b',intro[:115]) and born[:4] not in intro[:115]:continue
        # Retain a short introduction and attribution, never the article body.
        parts=re.split(r'(?<=[.!?])\s+(?=[A-Z])',intro)
        text=parts[0]
        for part in parts[1:]:
            if len(text)>180 or len(text)+len(part)>340:break
            text+=' '+part
        if len(text)>380:text=text[:375].rsplit(' ',1)[0]+'…'
        return dict(text=text,title=d['title'],revision=d.get('revision'))
    return None

def seerr(auth,route):
    return get(auth['seerr']+'/api/v1/'+route,{'X-Api-Key':auth['seerrKey']})

def details(auth,pid,name):
    actor=jelly(auth,'/Items/'+pid)
    if norm(actor.get('Name'))!=norm(name):raise ValueError('identity mismatch')
    tmdb=(actor.get('ProviderIds') or {}).get('Tmdb')
    born=(actor.get('PremiereDate') or '')[:10]
    rows=[]
    if auth.get('seerrKey'):
        if not tmdb:
            matches=seerr(auth,'search?query='+quote(name))['results']
            people=[r for r in matches if r.get('mediaType')=='person' and norm(r['name'])==norm(name) and r.get('knownForDepartment')=='Acting']
            if len(people)==1:tmdb=people[0]['id']
        if tmdb and str(tmdb).isdigit():
            person=seerr(auth,'person/'+str(tmdb))
            if norm(name)!=norm(person['name']) and norm(name) not in map(norm,person.get('alsoKnownAs') or []):
                raise ValueError('different actor')
            born=person.get('birthday') or born
            credits=seerr(auth,'person/'+str(tmdb)+'/combined_credits')
            seen=set()
            for c in sorted(credits.get('cast') or [],key=lambda r:r.get('voteCount') or 0,reverse=True):
                kind=c.get('mediaType')
                key=(kind,c['id'])
                title=c.get('title') or c.get('name')
                when=c.get('releaseDate') or c.get('firstAirDate') or ''
                role=c.get('character') or ''
                if not title or key in seen or not when or when>date.today().isoformat() or not when[:4].isdigit():continue
                if kind not in ('movie','tv') or c.get('adult') or re.search(r'\b(self|archive footage|himself|herself)\b',role,re.I):continue
                if set(c.get('genreIds') or []) & {10767,10763}:continue
                seen.add(key)
                rows.append(dict(title=title,year=int(when[:4]),tmdb=str(c['id']),kind=kind,role=role,
                                 available=(c.get('mediaInfo') or {}).get('status') in (4,5)))
    return dict(name=name,born=born,tmdb=tmdb,credits=rows)

def enrich(auth):
    root=DATA/'credits'
    root.mkdir(exist_ok=True)
    dest=root/'profiles.json'
    saved=read(dest) if dest.exists() else {}
    wanted={}
    for key in titles():
        catalog=read(DATA/(key+'-catalog.json'))
        cast={p['Name']:p['Id'] for p in catalog['cast']}
        for person in read(DATA/key/'movie.json')['people'].values():
            wanted[cast[person['name']]]=person['name']
    wikipedia_enabled=True
    for pid,name in wanted.items():
        if pid in saved and saved[pid].get('wiki') and (saved[pid].get('credits') or not auth.get('seerrKey')):continue
        try:
            entry=details(auth,pid,name)
        except (ValueError,OSError,KeyError) as e:
            print(name,'metadata',type(e).__name__,getattr(e,'code',''),flush=True)
            entry=saved.get(pid,dict(name=name,born='',credits=[]))
        if not entry['credits'] and saved.get(pid,{}).get('credits'):entry=saved[pid]
        entry['wiki']=saved.get(pid,{}).get('wiki')
        if wikipedia_enabled and not entry['wiki']:
            try:
                entry['wiki']=wiki(name,entry['born'])
            except (ValueError,OSError,KeyError) as e:
                print('wiki',type(e).__name__,getattr(e,'code',''),flush=True)
                if getattr(e,'code',0) in (403,429):wikipedia_enabled=False
        saved[pid]=entry
        save(dest,saved)
        print(name,len(entry['credits']),bool(entry.get('wiki')),flush=True)
        time.sleep(.55)
