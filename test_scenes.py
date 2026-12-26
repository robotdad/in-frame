import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from reviews import ReviewStore,publish
from scenes import Scenes

class LiveTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        (root/'scenes').mkdir()
        self.store=ReviewStore(root)
        self.key='1'*32
        self.actor='2'*32
        self.guest='3'*32
        self.source='4'*32
        self.sha='5'*64
        self.path=root/'scenes'/(self.key+'.json')
        self.data=dict(schema=1,source=dict(item=self.key,source=self.source,size=123,seconds=90),
                       sha256=self.sha,auto={'0':self.actor,'1':self.actor},review=['2'],
                       times={'0':[5,21],'1':[9],'2':[7,17]})
        publish(self.path,self.data)
        self.item=dict(Id=self.key,RunTimeTicks=900000000)
        directory=SimpleNamespace(photos={},names={self.actor:'Star',self.guest:'Guest'},
              items={self.key:dict(series='show',cast={self.guest:['Guest','Guest role']}),
                     'show':dict(cast={self.actor:['Star','Main role']})})
        self.live=Scenes(self.store,directory)

    def view(self,*positions,source=None,preview=None):
        players=[dict(id=str(i),time=t,key=preview) for i,t in enumerate(positions)]
        rows={p['id']:dict(NowPlayingItem=self.item,PlayState=dict(MediaSourceId=source or self.source))
              for p in players}
        self.live.update(players,rows)
        return [p.get('scene') for p in players]

    def test_animation_manual_only(self):
        self.live.directory.items['show']['animation']=True
        self.assertIsNone(self.view(9)[0])
        publish(self.store.destination/'decisions.json',{self.key+'/'+self.sha+'/2':self.guest})
        self.assertEqual([p['name'] for p in self.view(9)[0]['now']],['Guest'])

    def test_seek_two_screens_and_boundaries(self):
        before,current,past,later,gone,missing=self.view(4,12,13,51,52,None)
        self.assertIsNone(before)
        self.assertEqual([(p['role'],p['age']) for p in current['now']],[('Main role',3)])
        self.assertEqual(past['recent'][0]['age'],4)
        self.assertEqual(later['recent'][0]['age'],30)
        self.assertIsNone(gone)
        self.assertIsNone(missing)
        self.assertEqual(self.view(6)[0]['now'][0]['age'],1)
        self.assertIsNone(self.view(6,preview='curated')[0])
        for private in (self.key,self.actor,self.source,self.sha):
            self.assertNotIn(private,json.dumps(current))

    def test_same_position_new_decision(self):
        path=self.store.destination/'decisions.json'
        ref=self.key+'/'+self.sha+'/2'
        for choice in ({ref:'skip'},{ref:'bad'},{ref.replace(self.sha,'6'*64):self.guest}):
            publish(path,choice)
            self.assertFalse(self.view(17)[0]['now'])
        publish(path,{ref:self.guest})
        approved=self.view(17)[0]
        self.assertEqual(approved['now'][0]['name'],'Guest')
        self.assertEqual(approved['recent'][0]['name'],'Star')

    def test_version_and_fallback(self):
        self.assertIsNone(self.view(6,source='different')[0])
        self.item['RunTimeTicks']=1000000000
        self.assertIsNone(self.view(6)[0])
        self.item.update(RunTimeTicks=900000000,MediaSources=[dict(Id=self.source,Size=999)])
        self.assertIsNone(self.view(6)[0])
        self.item.pop('MediaSources')
        self.assertTrue(self.view(6)[0])
        publish(self.path,dict(self.data,auto={}))
        self.assertIsNone(self.view(6)[0])
        self.path.write_text('invalid')
        self.assertIsNone(self.view(6)[0])
        self.path.unlink()
        self.assertIsNone(self.view(6)[0])
        publish(self.path,self.data)
        self.assertTrue(self.view(6)[0])
