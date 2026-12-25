"""Make a contact sheet of repeated faces for manual cast assignment."""
from pathlib import Path
import numpy as np, cv2, sys
from library_data import DATA as data

def portrait(folder,t,b,size=100):
    im=cv2.imread(str(folder/'frames'/f'{t}.jpg'))
    x,y,w,h,_=b
    side=min(int(max(w*1.65,h*1.38)),*im.shape[:2])
    center=(float(np.clip(x,side/2,im.shape[1]-side/2)),float(np.clip(y-h*.10,side/2,im.shape[0]-side/2)))
    return cv2.resize(cv2.getRectSubPix(im,(side,side),center),(size,size),interpolation=cv2.INTER_CUBIC)

def groups(key):
    folder=data/key
    z=np.load(folder/'private.npz')
    v,t,b=z['v'],z['t'],z['b']
    print(key,len(t))
    sim=v@v.T
    left=np.ones(len(t),bool)
    sheet=np.zeros((8*101,5*247,3),np.uint8)
    rows=[]
    for j in range(40):
        vote=(sim>.43)@left.astype('f')
        vote[~left]=-1
        i=vote.argmax()
        if vote[i]<1: break
        idx=np.where(left & (sim[i]>.39))[0]
        centroid=v[idx].mean(axis=0)
        sims=v@(centroid/np.linalg.norm(centroid))
        left[idx]=False
        left[sims>.46]=False
        best=idx[np.argsort(-(sims[idx]+.12*b[idx,4]+.0012*b[idx,2]))]
        rows.append([int(x) for x in best])
        y,x=divmod(j,5); y*=101;x*=247
        for k,c in enumerate((best[0],best[len(best)//2])):
            sheet[y:y+100,x+100*k:x+100*(k+1)]=portrait(folder,t[c],b[c])
        cv2.putText(sheet,str(j),(x+201,y+33),0,.68,(255,255,255),1,cv2.LINE_AA)
        cv2.putText(sheet,str(len(idx)),(x+201,y+60),0,.45,(170,255,180),1,cv2.LINE_AA)
    import json
    (folder/'groups.json').write_text(json.dumps(rows))
    cv2.imwrite(str(folder/'groups.jpg'),sheet)

if __name__=='__main__':
    for key in sys.argv[1:]: groups(key)
