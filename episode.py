"""Compare one 1080p HEVC episode, including decode, GPU inference and grouping."""
import argparse, hashlib, json, platform, subprocess, time
from pathlib import Path
import numpy as np
import scan
from scan import cv2, ort

def fingerprint(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for buf in iter(lambda:f.read(1024*1024),b''): h.update(buf)
    return h.hexdigest()

def groups(v):
    # Same voting thresholds as groups.py, without writing a sheet on the worker.
    if len(v)>9000:
        # Limit pairwise memory on long cuts. Cluster even samples and assign the remainder.
        subset=v[np.linspace(0,len(v)-1,6500,dtype=int)]
        groups_found=groups(subset)
        centers=np.stack([subset[groups_found==i].mean(axis=0) for i in np.unique(groups_found) if i>=0])
        sim=v@(centers/np.linalg.norm(centers,axis=1,keepdims=True)).T
        return np.where(sim.max(axis=1)>.46,sim.argmax(axis=1),-1)
    scores=v@v.T
    labels=np.full(len(v),-1,dtype=int)
    for j in range(40):
        left=labels<0
        vote=(scores>.43)@left.astype('f')
        vote[~left]=-1
        i=vote.argmax()
        if vote[i]<1:break
        keep=left&(scores[i]>.39)
        mean=v[keep].mean(axis=0)
        labels[keep|(left&((v@(mean/np.linalg.norm(mean)))>.46))]=j
    return labels

def main():
    p=argparse.ArgumentParser()
    p.add_argument('source',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--cpu',action='store_true')
    p.add_argument('--software',action='store_true')
    p.add_argument('--codec',choices=['hevc','h264','av1'],default='hevc')
    p.add_argument('--frames',action='store_true',help='Retain private review frames outside timed runs')
    args=p.parse_args()
    out=args.dest
    out.mkdir(parents=True,exist_ok=False)
    if args.frames:(out/'frames').mkdir()
    names=('yoloface_8n','arcface_w600k_r50')
    receipt=dict(arch=platform.machine(),ort=ort.__version__,opencv=cv2.__version__,numpy=np.__version__,
                 hashes=[fingerprint(x) for x in [args.source]+[scan.models/(n+'.onnx') for n in names]],
                 decoder='software' if args.software else args.codec+'_cuvid',review=args.frames)
    cv2.setNumThreads(1)
    start=time.perf_counter()
    detect,encode=[scan.model(n,args.cpu) for n in names]
    receipt['providers']=[s.get_providers()[0] for s in (detect,encode)]
    decoder=['-threads','2'] if args.software else ['-c:v',receipt['decoder'],'-resize','640x360']
    cmd=['ffmpeg','-nostdin','-v','error',*decoder,'-i',str(args.source),'-map','0:v:0','-an','-sn','-filter_threads','1',
         '-vf','fps=1/2,scale=640:360','-pix_fmt','bgr24','-f','rawvideo','pipe:1']
    ts=[];boxes=[];vec=[];count=0
    init=time.perf_counter()
    with subprocess.Popen(cmd,stdout=subprocess.PIPE) as proc:
        try:
            while raw:=proc.stdout.read(640*360*3):
                t=count*2+1
                frame=np.frombuffer(raw,np.uint8).reshape(360,640,3)
                for v,b in scan.faces(frame,detect,encode):
                    ts.append(t);boxes.append(b);vec.append(v)
                if args.frames:
                    cv2.imwrite(str(out/'frames'/f'{t}.jpg'),frame,[cv2.IMWRITE_JPEG_QUALITY,90])
                count+=1
                if count%150==0:print(count,round(time.perf_counter()-init,2),flush=True)
        finally:
            if not proc.stdout.closed:proc.stdout.close()
        if proc.wait() or count<1 or not vec:raise RuntimeError('Incomplete decode or no detections')
    decoded=time.perf_counter()
    v=np.stack(vec)
    labels=groups(v)
    np.savez(out/'private.npz',t=ts,b=boxes,v=v,labels=labels)
    done=time.perf_counter()
    receipt.update(frames=count,detections=len(ts),clusters=int(labels.max()+1),
                   init_s=init-start,scan_s=decoded-init,group_write_s=done-decoded,total_s=done-start)
    (out/'receipt.json').write_text(json.dumps(receipt,indent=2))
    print(json.dumps(receipt),flush=True)
if __name__=='__main__': main()
