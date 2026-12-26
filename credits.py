"""Build the private cast index with Jellyfin metadata only."""
from collections import Counter
import json, sys, time
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from library_data import DATA

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):return None
client=build_opener(NoRedirect(),ProxyHandler({}))
def get(url,headers):
    with client.open(Request(url,headers=headers),timeout=40) as response:
        return json.load(response)

def save(path,data):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    temp.replace(path)

def jelly(auth,route,**params):
    from core import BASE as base
    return get(base+route+'?'+urlencode(dict(UserId=auth['user'],**params)),{'X-Emby-Token':auth['token']})

def compact(i):
    cast={}
    for p in i.get('People') or []:
        if p.get('Type') in ('Actor','GuestStar') and p.get('Id') and p.get('Name'):
            cast[p['Id']]=[p['Name'],p.get('Role') or '']
    return dict(title=i['Name'],year=i.get('ProductionYear'),kind=i['Type'],
                animation=any(g.casefold()=='animation' for g in i.get('Genres') or []),
                tmdb=(i.get('ProviderIds') or {}).get('Tmdb'),series=i.get('SeriesId'),
                season=i.get('ParentIndexNumber'),episode=i.get('IndexNumber'),cast=cast)

def scan(auth):
    start=time.monotonic()
    root=DATA/'credits'
    root.mkdir(parents=True,exist_ok=True)
    items={}
    for kind in ['Movie','Series','Episode']:
        offset=0
        while True:
            page=jelly(auth,'/Items',Recursive='true',IncludeItemTypes=kind,Fields='People,ProviderIds,Genres',
                       SortBy='SortName',StartIndex=offset,Limit=150,EnableImages='false',EnableUserData='false')
            total=page['TotalRecordCount']
            if offset==0:print(kind,total,flush=True)
            for i in page['Items']:
                if i['Type']!=kind or i['Id'] in items:raise ValueError('Catalog changed during paging')
                items[i['Id']]=compact(i)
            offset+=len(page['Items'])
            if offset>=total:break
            if not page['Items']:raise ValueError('Short page')
            time.sleep(.1)
    if not items:raise ValueError('Empty library')
    path=root/'index.json'
    save(path,items)
    results=dict(seconds=round(time.monotonic()-start,2),bytes=path.stat().st_size,
                 counts=Counter(i['kind'] for i in items.values()),
                 populated=Counter(i['kind'] for i in items.values() if i['cast']),
                 people=len({p for i in items.values() for p in i['cast']}),
                 credits=sum(len(i['cast']) for i in items.values()))
    save(root/'scan.json',results)
    print(results,flush=True)

if __name__=='__main__':
    from settings import load
    auth=load()
    if sys.argv[1:]==['scan']:scan(auth)
    elif sys.argv[1:]==['profiles']:
        from enrich import enrich
        enrich(auth)
    else:raise SystemExit('Use credits.py scan or credits.py profiles')
