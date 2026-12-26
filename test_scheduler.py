import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from hosted import App
from reviews import ReviewStore, publish
from scenes import Scheduler, Scenes
from worker import Worker

class QueueTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.store=ReviewStore(self.root)
        self.keys=[str(n)*32 for n in range(1,6)]
        self.directory=SimpleNamespace(items={k:dict(kind='Movie') for k in self.keys[:3]})
        self.source='a'*32
        self.secret='b'*64
        self.options=dict(workerSha256=hashlib.sha256(self.secret.encode()).hexdigest(),
                          priority=[self.keys[1]])
        publish(self.store.feed,dict(titles=[],scheduler=self.options))
        self.q=Scheduler(self.store)
        self.q.configure(self.directory)

    def view(self,keys,paused=False):
        players=[dict(id=k,key=None,time=5,paused=paused,scan='Waiting') for k in keys]
        rows={k:dict(NowPlayingItem=dict(Id=k,Type='Movie'),PlayState=dict(MediaSourceId=self.source))
              for k in keys}
        self.q.observe(players,rows)
        return [p['scan'] for p in players]

    def order(self):
        return [j['item'] for j in self.q.work(dict(op='list'))['jobs']]

    def test_household_arrivals_and_restart(self):
        a,b,c,d,e=self.keys
        self.q.arrivals([dict(Id=a,Type='Movie'),dict(Id=d,Type='Episode')])
        self.view([c])
        self.view([e,c,c])
        self.assertEqual(self.order(),[c,e,d,b,a])
        self.q=Scheduler(self.store)
        self.q.configure(self.directory)
        self.q.reset_live()
        self.assertEqual(self.order(),[e,d,b,a,c])
        self.view([a])
        self.assertEqual(self.order()[0],a)
        self.view([a],True)
        self.assertEqual(self.order()[-2],a)

    def test_leases_expire_and_wrong_source_is_refused(self):
        k=self.keys[0]
        self.view([k])
        claim=dict(op='claim',item=k,source=self.source)
        self.assertFalse(self.q.work(dict(claim,source='f'*32))['lease'])
        lease=self.q.work(claim)['lease']
        self.assertTrue(lease)
        self.assertFalse(self.q.work(claim)['lease'])
        self.assertNotIn(k,self.order())
        self.assertEqual(self.view([k]),['Processing'])
        self.assertFalse(self.q.work(dict(op='release',item=k,lease='0'*32))['ok'])
        self.assertTrue(self.q.work(dict(op='renew',item=k,lease=lease))['ok'])
        with patch('scenes.time.time',return_value=9999999999):
            self.assertEqual(self.view([k]),['Waiting'])
            self.assertTrue(self.q.work(claim)['lease'])
            self.assertFalse(self.q.work(dict(op='submitted',item=k,lease=lease))['ok'])

    def test_ready_without_recent_faces(self):
        k=self.keys[0]
        folder=self.root/'scenes'
        folder.mkdir()
        publish(folder/(k+'.json'),dict(schema=1,source=dict(item=k,source=self.source,seconds=150,
            size=123),sha256='c'*64,auto={},review=[],times={}))
        self.q.reconcile([])
        self.assertNotIn(k,self.order())
        scenes=Scenes(self.store,self.directory)
        player=dict(id='screen',time=40,key=None)
        row=dict(NowPlayingItem=dict(Id=k),PlayState=dict(MediaSourceId=self.source))
        scenes.update([player],{'screen':row})
        self.assertEqual(player['scan'],'Ready')
        self.assertNotIn('scene',player)
        row['PlayState']['MediaSourceId']='f'*32
        scenes.update([player],{'screen':row})
        self.assertEqual(player['scan'],'Waiting')

    def test_requests_are_deduplicated_and_cached(self):
        k=self.keys[0]
        self.q.request_profile(k)
        self.q.request_profile(k)
        self.assertEqual(self.q.work(dict(op='list'))['people'],[k])
        self.options['profiles']={k:dict(name='A',credits=[])}
        publish(self.store.feed,dict(titles=[],scheduler=self.options))
        self.q.configure(self.directory)
        self.assertFalse(self.q.request_profile(k))
        self.assertFalse(self.q.work(dict(op='list'))['people'])

    def test_worker_endpoint_is_separate_from_household(self):
        app=SimpleNamespace(local=False,open_lan=True,host='example.test',origin='https://example.test',
                            lib=SimpleNamespace(scheduler=self.q))
        headers=[(b'host',b'example.test'),(b'x-house-user',b'@lan'),(b'content-type',b'application/json')]
        scope=dict(headers=headers,path='/worker',method='POST')
        body=b'{"op":"list"}'
        self.assertEqual(App.serve(app,scope,body)[0],403)
        headers.append((b'x-inframe-worker',self.secret.encode()))
        status,response=App.serve(app,scope,body)
        self.assertEqual(status,200)
        self.assertIn('jobs',json.loads(response[0]))
        headers.append((b'origin',b'https://example.test'))
        self.assertEqual(App.serve(app,scope,body)[0],403)
        with self.assertRaises(ValueError):Worker('http://example.test',self.secret)
        publish(self.store.feed,dict(titles=[]))
        self.q.configure(self.directory)
        self.assertFalse(self.q.authorized(self.secret))
