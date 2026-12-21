"""Local-only regression tests. Run from any directory with python3 -B."""
import ast
import asyncio
import unittest
import replay_za as z


class Queue(unittest.TestCase):
    def test_boundary(self):
        self.assertEqual(z.schedule([(0,z.tone(10)),(30,z.tone(10)),(41,z.tone(10))]),
                         ([(0,240,20),(240,480,30),(480,720,61)],[(480,21)],71))
        r=z.play([(0,z.tone(10)),(50,z.tone(20))])
        self.assertEqual((r['voice_ms'],r['sustained_ms'],r['stall_ms']),(20,None,40))
        self.assertIsNone(z.play([])['voice_ms'])

    def test_prebuffer(self):
        for arm in z.ARMS:
            for n,when in [(149,103),(150,100),(151,100)]:
                r=asyncio.run(z.replay(arm,'测试。',[z.attempt(z.tone(n))]))
                self.assertEqual((r['wire_ms'],r['edge_ms'],r['web_start_ms']),(100,when,when+20))
                self.assertEqual(r['pcm_sha256'],z.digest(z.tone(n)))
            r=asyncio.run(z.replay(arm,'测试。',[z.attempt(z.tone(180),(100,60))]))
            self.assertEqual(r['web_packets'],[[260,3840],[420,480]])

    def test_no_alternative(self):
        for arm in ('Z','ZA'):
            r=asyncio.run(z.replay(arm,'测试。',[z.attempt(z.windows([0]))]))
            self.assertTrue(r['meta']['failed'])
            self.assertFalse(r['meta']['tail_cut'])
            self.assertEqual((r['wire_ms'],r['edge_ms'],r['audio_ms']),(None,None,0))


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c={r['key']:r for r in asyncio.run(z.examples())}

    def check(self,keys,arms):
        for key in keys:
            row=self.c[key]
            self.assertEqual(tuple(a for a in z.ARMS if row[a]['first_committed']),arms,key)
            for a in z.ARMS:
                r=row[a]
                self.assertEqual(r['meta']['attempts'],1 if a in arms else 2)
                if a not in arms:self.assertEqual(r['pcm_sha256'],z.digest(z.tone(160,.05,600)))

    def test_hiss_and_weak_boundary(self):
        self.check(['silence','weak_only'],())
        self.check(['pulse_4weak','pulse','pulse_5weak_low','weak_outside','real_10ms_plus_quiet'],('X',))
        self.check(['pulse_5weak_high','weak_before_pulse','pulse_in_hiss','weak_gapped'],('X','ZA'))
        self.assertEqual(self.c['pulse_5weak_high']['strong_bins'],[0])
        self.assertEqual(self.c['pulse_5weak_high']['weak_or_strong_bins'],list(range(6)))
        self.assertTrue(self.c['pulse_in_hiss']['ZA']['meta']['tail_cut'])

    def test_click_boundary(self):
        self.check(['three_clicks','four_outside','pulse_short_eos'],('X',))
        self.check(['four_clicks','loud_noise'],z.ARMS)
        self.assertFalse(self.c['pulse_short_eos']['X']['meta']['tail_cut'])
        self.assertEqual(self.c['pulse_short_eos']['X']['edge_ms'],103)
        negative=[r for r in self.c.values() if r['kind']=='negative']
        self.assertEqual(len(negative),16)
        self.assertEqual([sum(r[a]['first_committed'] for r in negative) for a in z.ARMS],[14,2,6])

    def test_weak_control_and_split(self):
        self.check(['tone20','tone20_split','delayed_tone'],z.ARMS)
        self.check(['tone_weak_anchor'],('X','ZA'))
        for key in ['tone20','tone20_split','delayed_tone']:
            self.assertEqual(len({self.c[key][a]['pcm_sha256'] for a in z.ARMS}),1)
        r=self.c['tone20_split']
        self.assertEqual([r[a]['wire_ms'] for a in z.ARMS],[100,260,260])
        self.assertEqual([r[a]['edge_ms'] for a in z.ARMS],[263]*3)

    def test_640_boundary(self):
        self.assertEqual(self.c['late_boundary640']['source_sha256'],self.c['late_boundary720']['source_sha256'])
        self.check(['late_boundary640'],('X',))
        self.check(['late_boundary720'],z.ARMS)


class Recordings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=asyncio.run(z.actual());cls.stats=z.summary(cls.rows)

    def test_outcomes(self):
        z.inputs()
        s=self.stats['all']
        self.assertEqual([s[k] for k in ('n','accepted','unique_text','unique_pcm','incomplete','tail_cut','no_active','missed_active')],
                         [82,67,29,69,12,3,12,3])
        for r in self.rows:
            self.assertEqual(r['source_complete'],bool(r['source_active_ms']))
            if r['X']['meta']['tail_cut']:self.assertEqual((r['key'],r['X']['meta']['error']),('pause_0','silence_stall'))
            if r['source_complete'] and not r['X']['first_committed']:
                self.assertEqual((r['key'],r['source_lead_ms'],r['source_active_ms']),('fruit_0',3900,1920))
            for arm in z.ARMS:
                self.assertEqual(r[arm]['first_committed'],r[arm]['sustained_ms'] is not None)
                self.assertEqual(r[arm]['meta']['attempts'],1)

    def test_paired(self):
        for name,delayed,means in [('all',[24,17],[88.2,55.7]),('langT23',[7,5],[67.3,42.1])]:
            d=self.stats[name]['delta']
            self.assertEqual([d[a]['voice_ms']['increased'] for a in z.ARMS[1:]],delayed)
            self.assertEqual([round(d[a]['voice_ms']['mean'],1) for a in z.ARMS[1:]],means)
        self.assertEqual(sorted(r['max_anchors'] for r in self.rows if 'max_anchors' in r),[1,1,1,2,2,3,3])

    def test_against_existing_playout(self):
        src=z.ROOT/'playout.py';tree=ast.parse(src.read_text());env={}
        tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='schedule']
        exec(compile(tree,str(src),'exec'),env)
        for row in self.rows:
            for a in z.ARMS:
                r=row[a];timeline=[[t,1,2*size] for t,size in r['web_packets']]
                _,gaps,end=env['schedule'](timeline)
                self.assertEqual((r['gaps'],r['end_ms']),(gaps,end))


if __name__=='__main__':unittest.main()
