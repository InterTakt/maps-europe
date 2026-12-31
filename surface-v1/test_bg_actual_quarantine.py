#!/usr/bin/env python3
"""Regression against immutable BG PBF-derived original records, no synthesis."""
import copy, hashlib, json, sys, unittest
from pathlib import Path
from unittest.mock import patch
from surface_plan import plan_water, expected_tile, area_shape, closure, prove_duplicate_hole
from surface_relations import polygons, quarantined_surface, QUARANTINED_BG, QUARANTINED_BG_SOURCE
from itosm_codec import encode, decode

FIXTURE_SHA='33cdce6178deab8009cb131c4341d39f550bc754211508f0238ece6f49b6526b'
TILES=[{'bbox':[23.2845,42.7125,23.2853,42.7131]},
       {'bbox':[24.154,41.804,24.171,41.817]},
       {'bbox':[23.3,42.8,23.4,42.9]}]
class ActualBG(unittest.TestCase):
    def setUp(self):
        raw=Path(sys.argv[1]).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),FIXTURE_SHA)
        d=json.loads(raw)
        self.assertEqual(d['source']['parent_sha256'],QUARANTINED_BG_SOURCE)
        self.assertEqual(len(d['elements']),170)
        self.nodes={o['id']:o for o in d['elements'] if o['type']=='node'}
        self.ways={o['id']:o for o in d['elements'] if o['type']=='way'}
        self.rels={o['id']:o for o in d['elements'] if o['type']=='relation'}
        self.assertEqual(set(self.rels),{18142180,19437230,19437231,8473115})
        self.assertEqual((len(self.nodes),len(self.ways),len(self.rels)),(161,5,4))
    def xy(self): return {i:(o['lon'],o['lat']) for i,o in self.nodes.items()}
    def wr(self): return {i:o['nodes'] for i,o in self.ways.items()}
    def plan(self,source=QUARANTINED_BG_SOURCE):
        with patch('surface_plan.source_inventory',return_value=(self.rels,self.rels,self.ways,self.nodes)),patch('surface_plan.digest',return_value=source):
            return plan_water('fixture',TILES)
    def test_exact_pinned_failures_and_independent_child(self):
        initial=copy.deepcopy((self.rels,self.ways,self.nodes));xy=self.xy();w=self.wr()
        for rid,(fp,reason) in QUARANTINED_BG.items():
            r=self.rels[rid]
            self.assertEqual(polygons(r,w,xy,self.rels,prove_duplicate_hole),[])
            q=quarantined_surface(r,w,xy,self.rels,reason)
            self.assertEqual(q['closureFingerprint'],fp)
            self.assertEqual(q['reason'],reason)
            self.assertEqual(q['sourceSHA256'],QUARANTINED_BG_SOURCE)
            self.assertEqual(q['geometryStatus'],'unresolved-not-rendered')
            self.assertTrue(q['rawRecordsRetained'])
            self.assertIsNone(quarantined_surface(r,w,xy,self.rels,reason+' changed'))
        g,fixed=area_shape(polygons(self.rels[8473115],w,xy,self.rels,prove_duplicate_hole))
        self.assertFalse(fixed);self.assertTrue(g.is_valid)
        self.assertAlmostEqual(g.area,2.571236252500927e-5,places=14)
        self.assertEqual((self.rels,self.ways,self.nodes),initial)
    def test_exact_raw_closure_and_roundtrip(self):
        initial=copy.deepcopy((self.rels,self.ways,self.nodes));p=self.plan()
        self.assertEqual(p['per_tile'],[{18142180},{19437230,19437231,8473115},set()])
        self.assertFalse(p['proof']['geometryComplete'])
        self.assertEqual(p['proof']['validWaterGeometryRelations'],1)
        self.assertEqual(p['proof']['unresolvedCoverage'],'conservative-raw-closure-bbox-not-water')
        qs={x['relation']:x for x in p['proof']['unresolvedGeometry']}
        self.assertEqual(set(qs),set(QUARANTINED_BG))
        self.assertEqual(qs[18142180]['affectedCells'],[TILES[0]['bbox']])
        for rid in (19437230,19437231):self.assertEqual(qs[rid]['affectedCells'],[TILES[1]['bbox']])
        union={}
        for i in range(len(TILES)):
            raw=expected_tile(p,i);union.update(raw)
            d={'bounds':TILES[i]['bbox'],'quelle':{'art':'pbf-ausschnitt','lizenz':'ODbL 1.0','attribution':'© OpenStreetMap-Mitwirkende','parent_sha256':QUARANTINED_BG_SOURCE,'zeitstand':'2026-12-29T21:22:51Z','edition':'surface-mp-v1'},'elements':list(raw.values())}
            self.assertEqual(decode(encode(d)),d)
        expected={(o['type'],i):o for items in (self.nodes,self.ways,self.rels) for i,o in items.items()}
        self.assertEqual(union,expected)
        self.assertEqual((self.rels,self.ways,self.nodes),initial)
    def test_pin_and_mutations_fail_closed(self):
        with self.assertRaisesRegex(ValueError,'not approved'):self.plan('a'*64)
        xy=self.xy();w=self.wr()
        for rid,(fp,reason) in QUARANTINED_BG.items():
            with self.subTest(rid=rid):
                r=self.rels[rid]
                rr=copy.deepcopy(r);rr['id']=99999999
                with self.assertRaises(ValueError):polygons(rr,w,xy,self.rels,prove_duplicate_hole)
                rr=copy.deepcopy(r);rr['tags']['test-mutated']='yes'
                with self.assertRaises(ValueError):polygons(rr,w,xy,self.rels,prove_duplicate_hole)
                rs=closure(r,self.rels);ways={m['ref'] for i in rs for m in self.rels[i]['members'] if m['type']=='way'}
                n=next(iter(w[next(iter(ways))])); changed=dict(xy);changed[n]=(xy[n][0]+1e-7,xy[n][1])
                self.assertIsNone(quarantined_surface(r,w,changed,self.rels,reason))
                with self.assertRaises(ValueError):polygons(r,w,changed,self.rels,prove_duplicate_hole)
        missing=self.rels.pop(19437231)
        with self.assertRaisesRegex(ValueError,'inventory changed'):self.plan()
        self.rels[19437231]=missing

if __name__=='__main__':
    if len(sys.argv)!=2:raise SystemExit('Pass exact CI fixture path')
    fixture=sys.argv[1]
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(ActualBG)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
