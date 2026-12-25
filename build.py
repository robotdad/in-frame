"""Turn reviewed clusters into private, source-specific sighting timelines."""
import json,sys
from groups import cv2, data, np, portrait

from library_data import read,titles

def build(key):
    folder=data/key
    reviewed=read(folder/'reviewed.json')
    labels={int(k):v for k,v in reviewed['labels'].items()}
    photos={int(k):v for k,v in reviewed.get('photos',{}).items()}
    picks=reviewed['picks']
    z=np.load(folder/'private.npz')
    t,v,b=z['t'],z['v'],z['b']
    groups=read(folder/'groups.json')
    cat=read(data/(key+'-catalog.json'))
    scan=read(folder/'scan.json')
    assert len(cat['sources'])==1 and scan['bytes']==cat['sources'][0]['Size']
    assert abs(scan['frames']*2-cat['seconds'])<2
    sheet=np.zeros((len(labels)*82,82*10,3),np.uint8)
    people={}
    centers=[]
    for j,group in enumerate(groups):
        mean=v[group].mean(axis=0)
        centers.append(mean/np.linalg.norm(mean))
    winners=v@np.stack(centers).T
    hits={}
    for row,(g,name) in enumerate(labels.items()):
        person=next(p for p in cat['cast'] if p['Name']==name)
        role=(person.get('Role') or name).split(' / ')[0]
        people[g]=dict(name=name,role=role,other=[[p['Name'],p['ProductionYear']] for p in person.get('Other',[])])
        order=groups[g]
        for col,i in enumerate(order[:10]):
            sheet[row*82:row*82+82,col*82:col*82+82]=portrait(folder,t[i],b[i],82)
        i=order[photos.get(g,0)]
        photo=portrait(folder,t[i],b[i],200)
        gamma=max(.62,min(1.,np.log(.42)/np.log(max(.03,photo.mean()/255))))
        photo=np.uint8(255*(photo/255.)**gamma)
        cv2.imwrite(str(folder/f'face{g}.jpg'),photo,[cv2.IMWRITE_JPEG_QUALITY,95])
        mask=(winners.argmax(axis=1)==g)&(winners[:,g]>.405)&(winners[:,g]-np.partition(winners,-2,axis=1)[:,-2]>.065)
        for sec in set(t[mask].tolist()): hits.setdefault(sec,[]).append(g)
    cv2.imwrite(str(folder/'review.jpg'),sheet)
    result=dict(key=key,title=cat['name'],year=cat['year'],duration=int(cat['seconds']),last=2*scan['frames']-1,people=people,hits=hits,picks=picks)
    (folder/'movie.json').write_text(json.dumps(result,separators=(',',':')),encoding='utf-8')
    print(key,len(people),len(hits),sum(map(len,hits.values())))
    # Inspect promising beats from the beginning, middle and end.
    candidates=sorted(hits,key=lambda s: (len(set(sum([hits.get(r,[]) for r in range(s-28,s,2)],[]))-set(hits[s]))>0,len(hits[s]),-min(hits[s]),s),reverse=True)
    selected=[]
    for s in candidates:
        if all(abs(s-r)>min(110,cat['seconds']/40) for r in selected): selected.append(s)
        if len(selected)==20: break
    thumbs=[]
    for s in sorted(selected):
        im=cv2.resize(cv2.imread(str(folder/'frames'/f'{s}.jpg')),(300,155))
        cv2.putText(im,f'{s} {hits[s]}',(5,148),0,.54,(0,255,255),1,cv2.LINE_AA)
        thumbs.append(im)
    if len(thumbs)==20:
        cv2.imwrite(str(folder/'choices.jpg'),np.vstack([np.hstack(thumbs[i:i+4]) for i in range(0,20,4)]))
if __name__=='__main__':
    for key in sys.argv[1:] or titles(): build(key)
