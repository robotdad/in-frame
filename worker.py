"""Optional pull client for a trusted offline producer. Python standard library only."""
import json
import re
import threading
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Worker:
    def __init__(self, origin, token):
        url = urlsplit(origin)
        if (url.scheme != 'https' or not url.hostname or url.username or url.password
                or url.path not in ('', '/') or url.query or url.fragment
                or not re.fullmatch('[a-f0-9]{64}', token)):
            raise ValueError('Expected a trusted HTTPS origin and a dedicated worker token')
        self.endpoint = origin.rstrip('/') + '/worker'
        self.token = token

    def post(self, op, **fields):
        body = json.dumps(dict(op=op, **fields)).encode()
        request = Request(self.endpoint, body, {'Content-Type': 'application/json',
                                               'X-InFrame-Worker': self.token})
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=8) as response:
            return json.load(response)

    def pending(self, offset=0):
        return self.post('list', offset=offset)

    def claim(self, item, source):
        lease = self.post('claim', item=item, source=source)['lease']
        if lease:
            return Lease(self, item, lease)


class Lease:
    """Renew while work is running. Check ownership again just before publishing."""
    def __init__(self, worker, item, lease):
        self.worker = worker
        self.fields = dict(item=item, lease=lease)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._heartbeat, daemon=True)
        self.thread.start()

    def renew(self):
        return not self.stop.is_set() and self.worker.post('renew', **self.fields)['ok']

    def _heartbeat(self):
        while not self.stop.wait(35):
            try:
                if self.renew():
                    continue
            except (ValueError, OSError, KeyError):
                pass
            self.stop.set()

    def close(self, submitted=False):
        self.stop.set()
        self.thread.join()
        return self.worker.post('submitted' if submitted else 'release', **self.fields)['ok']
