"""Shared data location. No per-film records or credentials in the app image."""
import os, json, re
from pathlib import Path

DATA=Path(os.environ.get('INFRAME_DATA',Path.home()/'.in-frame'/'data')).resolve()

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def titles():
    if not (DATA/'library.json').is_file():return {}
    library=read(DATA/'library.json')
    if library.get('schema')!=1:
        raise ValueError('Incompatible library schema')
    out={}
    for item in library['titles']:
        key=item['key']
        if not re.fullmatch('[a-z0-9][a-z0-9_-]{0,63}',key) or key in out:
            raise ValueError('Invalid or duplicate title key')
        out[key]=item
    return out
