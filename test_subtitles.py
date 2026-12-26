import unittest
from subtitles import recent,cues,track

class SubtitleTests(unittest.TestCase):
    def test_history_pages_use_playback_clock(self):
        sub=dict(Type='Subtitle',Index=2,IsTextSubtitleStream=True)
        paths=[]
        def page(before=None):
            return recent('item','cut',300,2,lambda _:dict(MediaStreams=[sub]),
                          lambda p:paths.append(p) or """WEBVTT

00:02:29.900 --> 00:02:31.000
First

00:04:29.500 --> 00:04:31.000
Across boundary

00:04:31.000 --> 00:04:33.000
Latest

00:05:00.001 --> 00:05:05.000
Spoiler
""",before)
        live=page()
        self.assertEqual(live['before'],270000)
        older=page(live['before'])
        self.assertEqual(older['before'],150000)
        self.assertIn('StartPositionTicks=1490000000',paths[-1])
        self.assertIn('EndPositionTicks=2710000000',paths[-1])
        self.assertEqual([l['text'] for l in older['lines']],['First','Across boundary'])
        self.assertFalse(any(l['current'] for l in older['lines']))
        self.assertEqual(page(5000)['before'],0)
        self.assertEqual(page(999999999)['lines'],live['lines'])
        self.assertIn('EndPositionTicks=3010000000',paths[-1])

    def test_window(self):
        text="""WEBVTT

00:00:00.000 --> 00:00:02.000
Old

1
00:00:30.500 --> 00:00:34.000
<i>How</i> are
you?

00:00:57.500 --> 00:01:02.000 align:center
Good &amp; well

00:01:00.001 --> 00:01:02.000
Next
"""
        lines=cues(text,60)
        self.assertEqual([s['text'] for s in lines],['How are you?','Good & well'])
        self.assertEqual([s['current'] for s in lines],[False,True])

    def test_exact_cut(self):
        sub=dict(Type='Subtitle',Index=2,Language='eng',IsTextSubtitleStream=True)
        details=dict(MediaSources=[dict(Id='one',MediaStreams=[dict(sub,IsTextSubtitleStream=False,Index=1),
                          dict(sub,Index=3,Language='spa'),sub])])
        self.assertIsNone(track(details,'two',None))
        self.assertEqual(track(details,'one',3)['Language'],'spa')
        paths=[]
        result=recent('id','one',60,-1,lambda i:details,lambda p:paths.append(p) or 'WEBVTT\n')
        self.assertEqual(result['state'],'ready')
        self.assertTrue(paths[0].startswith('/Videos/id/one/Subtitles/2/Stream.vtt?'))
        self.assertIn('StartPositionTicks=290000000',paths[0])
        self.assertEqual(recent('id','two',60,2,lambda i:details,None)['state'],'missing')
