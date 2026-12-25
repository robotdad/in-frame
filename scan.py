"""Face detection and encoding for the offline worker."""
from pathlib import Path
import json, os, subprocess, sys, time
import numpy as np
import cv2
import onnxruntime as ort

models=Path(os.environ.get('INFRAME_MODELS','models'))
template = np.float32([[38.2946,51.6963],[73.5318,51.5014],[56.0252,71.7366],[41.5493,92.3655],[70.7299,92.2041]])

def model(name,cpu=False):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    providers=['CPUExecutionProvider'] if cpu else ['CUDAExecutionProvider','CPUExecutionProvider']
    s = ort.InferenceSession(str(models/(name+'.onnx')), opts, providers=providers)
    if s.get_providers()[0]!=providers[0]: raise RuntimeError('Requested execution provider unavailable')
    s.disable_fallback()
    return s

def faces(im, detect, encode):
    h,w=im.shape[:2]
    buf = np.zeros((640,640,3),np.uint8)
    buf[:h,:w]=im
    out=detect.run(None,{'input':np.ascontiguousarray(buf.transpose(2,0,1)[None],np.float32)/255})[0][0].T
    rows=out[(out[:,4]>.62)&(out[:,2]>26)]
    if not len(rows): return
    boxes=rows[:,:4].copy()
    boxes[:,:2]-=boxes[:,2:]/2
    for i in cv2.dnn.NMSBoxes(boxes.tolist(),rows[:,4].tolist(),.62,.4):
        points=rows[i,5:].reshape(5,3)[:,:2].copy()
        mat,_=cv2.estimateAffinePartial2D(points,template,method=cv2.LMEDS)
        if mat is None: continue
        face=cv2.warpAffine(im,mat,(112,112))
        v=encode.run(None,{'input':cv2.dnn.blobFromImage(face,1/127.5,(112,112),(127.5,)*3,swapRB=True)})[0].ravel()
        yield v/np.linalg.norm(v), rows[i,:5]
