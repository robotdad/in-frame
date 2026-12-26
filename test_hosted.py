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

    def test_dialogue_history_uses_active_screen(self):
        screen='x'*16
        path='dialogue/'+screen+'/before/'
        lib=self.app.lib
        lib.dialogue[screen]=('item','one',203,4)
        with patch.object(lib,'status'),patch('core.recent',return_value={'state':'ready'}) as recent:
            self.assertEqual(self.get(path+'9000')[0],401)
            self.assertEqual(self.get(path+'-1',('a',))[0],404)
            self.assertEqual(self.get(path+'9'*13,('a',))[0],404)
            self.assertEqual(self.get(path+'9000',('a',))[0],200)
            recent.assert_called_once_with('item','one',203,4,lib.metadata,lib.fetch_vtt,9000)
            def changed(*args):
                lib.dialogue[screen]=('item','two',32,4)
                return {'state':'ready'}
            recent.side_effect=changed
            self.assertEqual(lib.captions(screen,9000),{'state':'ended'})

    def test_home_screen_icon(self):
        status,(icon,mime,_)=self.get('app-icon.png',('a',))
        self.assertEqual((status,mime),(200,'image/png'))
        self.assertEqual(icon[:8],b'\x89PNG\r\n\x1a\n')
        self.assertEqual(int.from_bytes(icon[16:20],'big'),180)
        self.assertEqual(int.from_bytes(icon[20:24],'big'),180)
        self.assertEqual(icon,(Path(__file__).parent/'docs/assets/apple-touch-icon.png').read_bytes())
        self.assertEqual(self.get('app-icon.png')[0],401)

    def test_title_metadata_and_fallback_privacy(self):
        lib=self.app.lib
        with patch.object(lib,'item',return_value=dict(Overview='A <i>short</i> synopsis',
                Genres=['Adventure'],RunTimeTicks=6000000000)):
            self.assertEqual(lib.describe('title'),dict(overview='A short synopsis',genres=['Adventure'],minutes=10))
        with patch('core.build_opener') as opener:
            lib.auth={'token':'private'}
            opener.return_value.open.side_effect=OSError
            self.assertIsNone(lib.cast_photo('a'*32,'/a.jpg'))
            calls=opener.return_value.open.call_args_list
            self.assertEqual(len(calls),2)
            self.assertIn('private',dict(calls[0].args[0].header_items()).values())
            self.assertFalse(calls[1].args[0].header_items())
            self.assertEqual(calls[1].args[0].full_url,'https://image.tmdb.org/t/p/w185/a.jpg')
            self.assertIsNone(lib.cast_photo('a'*32,'https://other.invalid/1.jpg'))
            self.assertEqual(len(calls),3)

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

    def test_new_credit_snapshot(self):
        root=Path(self.tmp.name)
        (root/'credits').mkdir()
        index=root/'credits/index.json'
        with patch('core.DATA',root):
            index.write_text(json.dumps({'a':dict(kind='Movie',title='New title',cast={})}))
            self.app.lib.credit_check=0
            self.get('settings',('a',))
            directory=self.app.lib.directory
            self.assertEqual(directory.items['a']['title'],'New title')
            self.assertIs(directory,self.app.lib.scenes.directory)
            index.write_text('{')
            self.app.lib.credit_check=0
            self.get('settings',('a',))
            self.assertIs(directory,self.app.lib.directory)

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
        self.assertIn('auth_request /verify',web_settings(cfg)['APP_ACCESS'])
        self.assertEqual(web_settings(dict(cfg,open_lan=True))['APP_ACCESS'],'set $member "@lan";')
        with self.assertRaises(ValueError):web_settings(dict(cfg,open_lan='false'))
        self.assertIn('allow 10.0.2.0/24',web_settings(cfg)['LAN'])
        with self.assertRaises(ValueError):web_settings(dict(cfg,additional_lans=['0.0.0.0/0']))

    def test_open_lan_has_no_owner_identity(self):
        self.assertEqual(self.get('',('@lan',))[0],401)
        self.app.open_lan=True
        self.assertEqual(self.get('')[0],401)
        self.assertEqual(self.get('',('a',))[0],401)
        self.assertEqual(self.get('',('@lan','a'))[0],401)
        settings=json.loads(self.get('settings',('@lan',))[1][0])
        self.assertTrue(settings['lan'])
        self.assertFalse(settings['owner'])
        self.assertEqual(self.get('admin/updates',('@lan',))[0],404)
        with patch.object(self.app.lib.reviews,'submit',return_value=200):
            headers=[(b'host',b'screen.test'),(b'origin',b'https://screen.test'),
                     (b'x-house-user',b'@lan'),(b'content-type',b'application/json'),(b'x-inframe',b'1')]
            post=dict(path='/reviews',method='POST',headers=headers)
            self.assertEqual(self.app.serve(post,b'{}')[0],200)
            self.assertEqual(self.app.serve(dict(post,headers=headers[:-1]),b'{}')[0],403)
