import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from reviews import ReviewStore,decisions,publish

class Reviews(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=ReviewStore(self.root)
        self.key='a'*32
        self.person='c'*32
        self.ref=self.key+'/'+'b'*64+'/4'
        file='samples/'+self.key+'/4-1.jpg'
        card=dict(ref=self.ref,pics=[dict(src=file,time=17),dict(src='../private.npy',time=25)],
                  count=5,reasons=['weak likeness'],person=self.person)
        self.title=dict(key=self.key,title='Movie',detail='1957',item='opaque',portraits=[],
                        cast={self.person:'Actor'},cards=[card])
        path=self.root/file
        path.parent.mkdir(parents=True)
        path.write_bytes(b'jpeg')
        publish(self.store.feed,dict(titles=[self.title]))
        self.row=json.loads(self.store.get('reviews')[0])[0]
        self.data=json.loads(self.store.get('reviews/'+self.row['id'])[0])
        self.card=self.data['cards'][0]

    def body(self,person=None):
        return json.dumps(dict(title=self.row['id'],card=self.card['id'],
                               person=person or self.card['person'])).encode()

    def test_projection(self):
        self.assertEqual(self.row['count'],1)
        for private in (self.key,self.person,self.ref,'.npy','samples/'):
            self.assertNotIn(private,json.dumps(self.data))
        self.assertIsNone(self.store.get('reviews/photo/../private.npy'))
        self.assertIsNone(self.card['pics'][1]['src'])
        self.assertEqual(self.store.get(self.card['pics'][0]['src']),(b'jpeg','image/jpeg','no-store'))

    def test_character_picker_and_pending_thumbnails(self):
        self.title.update(roles={self.person:'Pilot (voice)'},animation=True,portraits=[self.person])
        publish(self.store.feed,dict(titles=[self.title]))
        store=ReviewStore(self.root)
        row=json.loads(store.get('reviews')[0])[0]
        data=json.loads(store.get('reviews/'+row['id'])[0])
        self.assertTrue(data['animation'])
        self.assertEqual(data['cast'][0]['role'],'Pilot (voice)')
        self.assertIsNone(data['cast'][0]['photo'])
        self.assertIsNone(data['cards'][0]['person'])
        self.assertEqual(row['examples'],[dict(id=self.card['id'],suggested=False,src=self.card['pics'][0]['src'])])
        self.assertEqual(store.submit(self.body()),200)
        self.assertEqual(json.loads(store.get('reviews')[0]),[])

    def test_cast_stills_are_scoped_and_opaque(self):
        actor=self.person
        other='e'*32
        self.title['portraits']=[actor]
        def candidate(source,group,method):
            return dict(src=f'samples/{source}/{group}-1.jpg',method=method,
                        ref=f"{source}/{'b'*64}/{group}")
        def person(look):
            self.title['looks']={actor:look}
            publish(self.store.feed,dict(titles=[self.title]))
            store=ReviewStore(self.root)
            data=json.loads(store.get('reviews/'+self.row['id'])[0])
            for private in (self.key,other,self.person,'samples/','references/'):
                self.assertNotIn(private,json.dumps(data))
            return data['cast'][0]
        approved=person(candidate(other,2,'approved'))
        self.assertTrue(approved['look']['otherEpisode'])
        self.assertEqual(approved['look']['method'],'approved')
        self.assertTrue(approved['photo'])
        same=person(candidate(self.key,1,'auto'))
        self.assertFalse(same['look']['otherEpisode'])
        self.assertEqual(same['look']['method'],'auto')
        for bad in (None,{},candidate(self.key,4,'approved'),candidate(self.key,1,'review'),
                    dict(candidate(other,2,'approved'),src='../secret.jpg'),
                    dict(candidate(other,2,'auto'),src=f'samples/{self.key}/2-1.jpg'),
                    dict(candidate(other,2,'auto'),src=f'samples/{other}/3-1.jpg')):
            self.assertNotIn('look',person(bad))
        self.title['animation']=True
        self.assertNotIn('look',person(candidate(other,2,'auto')))
        self.assertIsNone(person(candidate(other,2,'approved'))['photo'])
        self.assertIn('look',person(candidate(other,2,'approved')))

    def test_gallery_restricts_sample_paths(self):
        src=self.title['cards'][0]['pics'][0]['src']
        good=dict(src=src,method='approved',person=self.person,item=self.key)
        publish(self.store.feed,dict(titles=[self.title],gallery=[
            good,dict(good,item='d'*32),dict(good,person='e'*32,method='pending'),
            dict(good,person='f'*32,src='../secret.jpg')]))
        stills=self.store.stills()
        self.assertEqual(list(stills),[(self.person,self.key)])
        url,method=stills[self.person,self.key]
        self.assertEqual(method,'approved')
        self.assertEqual(self.store.get(url)[0],b'jpeg')

    def test_stale(self):
        for body in (b'null',b'broken',self.body('wrong'),self.body(self.person)):
            self.assertEqual(self.store.submit(body),400)
        self.title['cards'][0]['ref']=self.ref.replace('b','d')
        publish(self.store.feed,dict(titles=[self.title]))
        self.assertEqual(self.store.submit(self.body()),409)
        self.assertEqual(decisions(self.root),{})

    def action(self,action,nonce='d'*32):
        return json.dumps(dict(json.loads(self.body(action)),nonce=nonce)).encode()

    def test_queue_categories(self):
        other=dict(self.title['cards'][0],ref=self.ref[:-1]+'5',person=None)
        self.title['cards'].append(other)
        publish(self.store.feed,dict(titles=[self.title]))
        examples=json.loads(self.store.get('reviews')[0])[0]['examples']
        self.assertEqual([x['suggested'] for x in examples],[True,False])
        self.title['animation']=True
        publish(self.store.feed,dict(titles=[self.title]))
        row=json.loads(self.store.get('reviews')[0])[0]
        self.assertTrue(row['animation'])
        self.assertFalse(any(x['suggested'] for x in row['examples']))

    def test_dismiss_then_undo(self):
        self.assertEqual(self.store.submit(self.body('dismiss')),400)
        self.assertEqual(self.store.submit(self.action('undo','bad')),400)
        self.assertEqual(self.store.submit(self.action('dismiss')),200)
        reopened=ReviewStore(self.root)
        self.assertEqual(json.loads(reopened.get('reviews')[0]),[])
        self.assertEqual(json.loads(reopened.get('reviews/'+self.row['id'])[0])['cards'],[])
        self.assertEqual(reopened.submit(self.body()),409)
        self.assertEqual(reopened.submit(self.action('undo','f'*32)),409)
        self.assertEqual(decisions(self.root),{})
        self.assertEqual(reopened.submit(self.action('undo')),200)
        self.assertEqual(json.loads(reopened.get('reviews')[0]),[self.row])
        self.assertEqual(reopened.submit(self.body()),200)
        self.assertEqual(reopened.submit(self.action('undo')),409)
        self.assertEqual(decisions(self.root),{self.ref:self.person})

    def test_dismissal_deadline_and_restart(self):
        with patch('reviews.time.time',return_value=100):
            self.assertEqual(self.store.submit(self.action('dismiss')),200)
        reopened=ReviewStore(self.root)
        with patch('reviews.time.time',return_value=129):
            reopened.finalize()
            self.assertEqual(decisions(self.root),{})
        with patch('reviews.time.time',return_value=130):
            self.assertEqual(reopened.submit(self.action('undo')),409)
            reopened.finalize()
            reopened.finalize()
        self.assertEqual(decisions(self.root),{self.ref:'skip'})
        self.assertEqual(reopened.pending_dismissals(),{})
        self.assertEqual(reopened.submit(self.action('undo')),409)

    def test_stale_undo_does_not_cancel_a_new_dismissal(self):
        self.assertEqual(self.store.submit(self.action('dismiss')),200)
        self.assertEqual(self.store.submit(self.action('undo')),200)
        self.assertEqual(self.store.submit(self.action('dismiss','e'*32)),200)
        self.assertEqual(self.store.submit(self.action('undo')),409)
        self.assertEqual(self.store.submit(self.action('undo','e'*32)),200)

    def test_first_decision_wins(self):
        with ThreadPoolExecutor(2) as workers:
            result=list(workers.map(self.store.submit,[self.body(),self.body('skip')]))
        self.assertEqual(sorted(result),[200,409])
        self.assertEqual(decisions(self.root),{self.ref:self.person if result[0]==200 else 'skip'})
        self.assertEqual(json.loads(ReviewStore(self.root).get('reviews')[0]),[])

    def test_separate_decisions(self):
        dest=self.root/'writable'
        dest.mkdir()
        store=ReviewStore(self.root,dest)
        self.assertEqual(store.submit(self.body()),200)
        self.assertEqual(decisions(dest),{self.ref:self.person})
        self.assertEqual(decisions(self.root),{})
