import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from hosted import App
from core import sessions
from deploy.house_apps.install import web_settings

class HostedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        with patch('core.titles',return_value={}),patch('core.Directory') as directory:
            directory.return_value.settings={'search':False}
            self.app=App(dict(origin='https://screen.test',members={'a':{'owner':True},'b':{'owner':False}}),None)

    def get(self,name,users=(),host='screen.test',other=()):
        headers=[(b'host',host.encode()),*[(b'x-house-user',u.encode()) for u in users],*other]
        return self.app.serve(dict(path='/'+name,method='GET',headers=headers))

    def test_membership(self):
        self.assertEqual(self.get('')[0],401)
        self.assertEqual(self.get('',('a','b'))[0],401)
        self.assertEqual(self.get('',('unknown',))[0],401)
        self.assertEqual(self.get('',('a',),'wrong.test')[0],403)
        self.assertEqual(self.get('',('a',),other=[(b'origin',b'https://elsewhere.test')])[0],403)
        self.assertEqual(self.get('',('b',))[0],200)
        self.assertEqual(self.get('../observer.json',('a',))[0],404)
        self.assertEqual(self.get('credits/index.json',('a',))[0],404)
        self.assertTrue(json.loads(self.get('settings',('a',))[1][0])['owner'])
        self.assertFalse(json.loads(self.get('settings',('b',))[1][0])['owner'])
        self.assertEqual(json.loads(self.get('_house/health')[1][0]),{'ready':True,'active':False})

    def test_owner_reviews(self):
        with patch.object(self.app.lib.reviews,'get',return_value=(b'[]','application/json','no-store')):
            for path in ('reviews','reviews/photo/abc','reviews/abc'):
                self.assertEqual(self.get(path,('b',))[0],404)
                self.assertEqual(self.get(path,('a',))[0],200)
        def post(user='a',origin=b'https://screen.test',size=2):
            headers=[(b'host',b'screen.test'),(b'origin',origin),(b'x-house-user',user.encode()),
                     (b'content-type',b'application/json'),(b'x-inframe',b'1')]
            return self.app.serve(dict(path='/reviews',method='POST',headers=headers),b' '*size)[0]
        with patch.object(self.app.lib.reviews,'submit',return_value=200) as save:
            self.assertEqual(post('b'),403)
            self.assertEqual(post(origin=b'null'),403)
            self.assertEqual(post(size=1025),413)
            save.assert_not_called()
            self.assertEqual(post(),200)
            save.assert_called_once()

    def test_visibility(self):
        row=dict(UserId='me',Id='one',NowPlayingItem=dict(Id='a'),PlayState=dict(MediaSourceId='b',PositionTicks=10000000))
        rows=[row,dict(row,UserId='other',Id='two')]
        self.assertEqual(len(sessions(rows,'me',{('a','b'):'title'})),1)
        self.assertEqual(len(sessions(rows,'me',{('a','b'):'title'},True)),2)
        fallback=sessions([row],'me',{},False,lambda i:dict(title='Movie'))
        self.assertIsNone(fallback[0]['key'])
        self.assertEqual(fallback[0]['time'],1)

    def test_lans(self):
        cfg=dict(app='in-frame',origin='https://screen.test',lan='10.0.1.0/24',ip='10.0.1.2',additional_lans=['10.0.2.0/24'])
        self.assertIn('allow 10.0.2.0/24',web_settings(cfg)['LAN'])
        with self.assertRaises(ValueError):web_settings(dict(cfg,additional_lans=['0.0.0.0/0']))
