"""Load operator-owned settings outside the application source."""
import os,re
from pathlib import Path
from urllib.parse import urlsplit
from library_data import DATA,read

def load():
    cfg=read(Path(os.environ.get('INFRAME_CONFIG',DATA.parent/'observer.json')))
    if not re.fullmatch(r'[a-fA-F0-9]{32}',cfg['user']) or not cfg['token']:
        raise ValueError('Set the observer user ID and token')
    for key in ['jellyfin','seerr']:
        if not cfg.get(key) and key=='seerr':continue
        u=urlsplit(cfg[key])
        if not u.hostname or u.username or u.password or u.query or u.fragment or u.scheme not in ('http','https'):
            raise ValueError('Invalid service address')
        cfg[key]=cfg[key].rstrip('/')
    if cfg.get('seerrKey') and not cfg.get('seerr','').startswith('https://'):
        raise ValueError('Seerr profile imports require HTTPS')
    cfg['household']=cfg.get('household') is True
    os.environ['INFRAME_JELLYFIN']=cfg['jellyfin']
    return cfg
