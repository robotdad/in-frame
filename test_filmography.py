import json, tempfile, unittest
from pathlib import Path
from filmography import Directory, handle
from credits import compact

class CreditsTests(unittest.TestCase):
    def test_billing_guest_order_and_dated_stills(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'credits'
            folder.mkdir()
            items={'episode':dict(kind='Episode',series='show',year=2015,cast={'guest':['Anna','Guest']}),
                   'show':dict(kind='Series',title='Show',year=1994,cast={'lead':['Zoe','Lead']}),
                   'movie':dict(kind='Movie',title='Film',year=2000,cast={'lead':['Zoe','Lead'],'guest':['Anna','Guest']})}
            (folder/'index.json').write_text(json.dumps(items))
            directory=Directory(Path(tmp))
            stills={('lead','episode'):('example.jpg','approved')}
            for title in ('show','movie'):
                result=directory.cast(handle(title),stills)
                self.assertEqual([p['name'] for p in result['people']],['Zoe','Anna'])
            self.assertEqual(directory.cast(handle('show'),stills)['people'][0]['photo'],'example.jpg')
            actor=directory.person(handle('lead'),stills)
            self.assertEqual([r['year'] for r in actor['dated']],[2015])
            self.assertEqual(actor['photo'],'cast-photo/'+handle('lead'))
            self.assertEqual(directory.person(handle('lead'))['dated'],[])
            extra={'lead':dict(name='Zoe',credits=[dict(title='Elsewhere',kind='movie',
                   role='Lead',year=1998,tmdb='31')])}
            self.assertEqual(directory.person(handle('lead'),extras=extra)['more'][0]['title'],'Elsewhere')
            extra['lead']['name']='Another Person'
            self.assertFalse(directory.person(handle('lead'),extras=extra)['more'])

    def test_optional(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Directory(Path(tmp))
            self.assertFalse(d.settings['seerrUrl'])
            self.assertFalse(d.settings['search'])
            self.assertIsNone(d.person('missing'))
            self.assertEqual(d.search('anything'),[])

    def test_roles_and_provider_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'credits'
            folder.mkdir()
            items={
                'show':dict(title='Example',kind='Series',tmdb='1',year=2000,cast={}),
                'ep1':dict(kind='Episode',series='show',cast={'actor':['Renée','Guest']}),
                'ep2':dict(kind='Episode',series='show',cast={'actor':['Renée','Guest']}),
                'movie':dict(title='Example',kind='Movie',tmdb='1',year=2000,cast={})}
            (folder/'index.json').write_text(json.dumps(items))
            rows=[dict(title='Example',year=2000,kind='movie',role='Lead',tmdb='1'),
                  dict(title='Elsewhere',year=2020,kind='tv',role='Lead',tmdb='2'),
                  dict(title='Awaiting scan',year=2021,kind='tv',role='Lead',tmdb='3',available=True)]
            (folder/'profiles.json').write_text(json.dumps({'actor':dict(name='Renée',credits=rows)}))
            d=Directory(Path(tmp))
            actor=d.search('renee')[0]
            self.assertEqual(actor['name'],'Renée')
            detail=d.person(actor['profile'])
            self.assertEqual([r['role'] for r in detail['local']],['Lead','Guest'])
            self.assertEqual([r['title'] for r in detail['more']],['Elsewhere'])
            self.assertEqual(len(d.cast(handle('show'))['people']),1)
            self.assertIsNone(d.cast('missing'))
            self.assertNotIn('actor',json.dumps(detail))
            self.assertEqual(len(d.search('example')),2)

    def test_no_paths_images_or_directors(self):
        entry=compact(dict(Name='Example',Type='Movie',Path='private',People=[
            dict(Name='Guest',Id='a',Type='GuestStar',ImageTags=['private']),
            dict(Name='Crew',Id='b',Type='Director')]))
        self.assertEqual(entry['cast'],{'a':['Guest','']})
        self.assertNotIn('private',json.dumps(entry))
