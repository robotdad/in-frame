"""ASGI adapter for the House Apps authenticated Unix socket or a loopback demo."""
import asyncio
import os
import socket
from pathlib import Path
from urllib.parse import urlsplit
from library_data import read
from settings import load

class App:
    def __init__(self,config,auth,local=False):
        from core import Library
        self.local=local
        self.active=0
        self.members=config['members']
        self.open_lan=config.get('open_lan') is True
        self.origin=config['origin']
        origin=urlsplit(self.origin)
        if not local and (origin.scheme!='https' or not origin.hostname or origin.path or origin.query or
                          origin.fragment or origin.username or not any(m.get('owner') is True for m in self.members.values())):
            raise ValueError('Expected a private HTTPS origin and an administrator')
        self.host=origin.netloc
        self.lib=Library(auth)

    def serve(self,scope,body=b''):
        from core import resource
        name=scope['path'][1:]
        post=scope['method']=='POST' and name in ('reviews','worker')
        if scope['method']!='GET' and not post:return 405,None
        if name=='_house/health' and not self.local:
            import json
            return 200,(json.dumps(dict(ready=True,active=self.active>0)).encode(),'application/json','no-store')
        def headers(key):return [v.decode('latin1') for k,v in scope['headers'] if k.lower()==key]
        if headers(b'host')!=[self.host] or headers(b'origin') not in ([],[self.origin]):
            return 403,None
        if headers(b'sec-fetch-site')==['cross-site']:return 403,None
        settings={}
        if not self.local:
            users=headers(b'x-house-user')
            if self.open_lan and users==['@lan']:
                settings=dict(hosted=True,owner=False,lan=True)
            elif len(users)==1 and users[0] in self.members and not self.open_lan:
                settings=dict(hosted=True,owner=self.members[users[0]].get('owner') is True)
            else:return 401,None
        if post:
            if name=='worker':
                import json
                queue=self.lib.scheduler
                keys=headers(b'x-inframe-worker')
                if (headers(b'origin') or len(keys)!=1 or not queue.authorized(keys[0])
                        or headers(b'content-type')!=['application/json']):return 403,None
                if len(body)>1024:return 413,None
                try:
                    data=json.loads(body)
                    if not isinstance(data,dict):return 400,None
                    result=queue.work(data)
                except (ValueError,TypeError,RecursionError):return 400,None
                return 200,(json.dumps(result).encode(),'application/json','no-store')
            if not self.local and not (settings['owner'] or settings.get('lan')):return 403,None
            if (headers(b'origin')!=[self.origin] or headers(b'x-inframe')!=['1'] or
                    headers(b'content-type')!=['application/json']):return 403,None
            if len(body)>1024:return 413,None
            return self.lib.reviews.submit(body),None
        if name=='search':name+='?'+scope['query_string'].decode('ascii','replace')
        result=resource(self.lib,name,settings)
        return (200,result) if result else (404,None)

    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return
        counted=scope['path']!='/_house/health'
        self.active+=int(counted)
        try:
            payload=b''
            if scope['method']=='POST' and scope['path'] in ('/reviews','/worker'):
                while len(payload)<=1024:
                    event=await receive()
                    if event['type']=='http.disconnect':return
                    payload+=event['body'][:1025]
                    if not event.get('more_body'):break
            status,response=await asyncio.to_thread(self.serve,scope,payload)
            body,mime,cache=response or (b'','text/plain','no-store')
            headers=[(b'content-type',mime.encode()),(b'cache-control',cache.encode()),
                     (b'referrer-policy',b'no-referrer'),(b'x-content-type-options',b'nosniff'),
                     (b'content-security-policy',b"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")]
            await send(dict(type='http.response.start',status=status,headers=headers))
            await send(dict(type='http.response.body',body=body))
        finally:self.active-=int(counted)

def main():
    import uvicorn
    import sys
    local=sys.argv[1:]==['--local']
    if not local and os.getuid()==0:raise SystemExit('Run under the app UID')
    auth=load()
    config=dict(origin='http://127.0.0.1:8764',members={}) if local else read(Path('/etc/app.json'))
    app=App(config,auth,local)
    import threading
    threading.Thread(target=app.lib.watch,daemon=True,name='library-watcher').start()
    opts=dict(access_log=False,proxy_headers=False,lifespan='off',ws='none',limit_concurrency=48)
    if local:
        uvicorn.run(app,host='127.0.0.1',port=8764,**opts)
        return
    target=Path('/run/app/app.sock')
    if target.is_socket():target.unlink()
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind(str(target))
        target.chmod(0o660)
        sock.listen(128)
        uvicorn.Server(uvicorn.Config(app,**opts)).run(sockets=[sock])
if __name__=='__main__':main()
