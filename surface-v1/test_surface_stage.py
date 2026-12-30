import unittest
from unittest.mock import patch
from shapely.geometry import box
from surface_plan import plan_water,expected_tile,area_shape,closure
from surface_relations import polygons
from itosm_codec import encode,decode
class SurfaceTests(unittest.TestCase):
 def setUp(self):
    pts={1:(0,0),2:(4,0),3:(4,4),4:(0,4),5:(1,1),6:(3,1),7:(3,3),8:(1,3),9:(1.5,1.5),10:(2.5,1.5),11:(2.5,2.5),12:(1.5,2.5)}
    self.nodes={i:{'type':'node','id':i,'lon':p[0],'lat':p[1],'tags':{}} for i,p in pts.items()}
    self.ways={100:{'type':'way','id':100,'nodes':[1,2,3],'tags':{}},101:{'type':'way','id':101,'nodes':[1,4,3],'tags':{}},102:{'type':'way','id':102,'nodes':[5,6,7,8,5],'tags':{}},103:{'type':'way','id':103,'nodes':[9,10,11,12,9],'tags':{}}}
    self.parent={'type':'relation','id':65901,'tags':{'natural':'water','type':'multipolygon'},'members':[{'type':'way','ref':100,'role':'outer'},{'type':'relation','ref':21495386,'role':'inner'},{'type':'way','ref':101,'role':'outer'}]}
    self.child={'type':'relation','id':21495386,'tags':{'type':'multipolygon'},'members':[{'type':'way','ref':102,'role':'outer'},{'type':'way','ref':103,'role':'inner'}]}
    self.roots={65901:self.parent};self.rels={65901:self.parent,21495386:self.child}
 def test_nested_parity_and_full_closure(self):
    tiles=[{'bbox':[.1,.1,.2,.2]},{'bbox':[1.1,1.1,1.2,1.2]},{'bbox':[1.7,1.7,1.8,1.8]}]
    with patch('surface_plan.source_inventory',return_value=(self.roots,self.rels,self.ways,self.nodes)),patch('surface_plan.digest',return_value='a'*64):
        p=plan_water('fixture',tiles)
    self.assertEqual(p['per_tile'],[{65901,21495386},set(),{65901,21495386}])
    self.assertEqual(len(expected_tile(p,0)),18);self.assertEqual(expected_tile(p,0),expected_tile(p,2))
    self.assertEqual(expected_tile(p,1),{});self.assertEqual(expected_tile(p,0)[('relation',65901)],self.parent)
 def test_itosm2_raw_nested_roundtrip(self):
    data={'bounds':[0,0,4,4],'quelle':{'art':'pbf-ausschnitt','lizenz':'ODbL 1.0','attribution':'© OpenStreetMap-Mitwirkende','parent_sha256':'a'*64,'zeitstand':'2026-12-29T00:00:00Z','edition':'surface-mp-v1'},'elements':[*self.nodes.values(),*self.ways.values(),*self.rels.values()]}
    self.assertEqual(decode(encode(data)),data)
 def test_self_touch_linework_preserves_area(self):
    points=[(0,0),(1,0),(1,1),(0,1),(0,0),(-1,0),(-1,-1),(0,-1),(0,0)]
    g,fixed=area_shape([{'outer':points,'inner':[]}])
    self.assertTrue(fixed);self.assertAlmostEqual(g.area,2)
 def test_missing_nested_fails(self):
    with self.assertRaises(ValueError):closure(self.parent,{65901:self.parent})
 def test_cyclic_nested_fails(self):
    child={**self.child,'members':[{'type':'relation','ref':65901,'role':'outer'}]}
    with self.assertRaises(ValueError):closure(self.parent,{65901:self.parent,21495386:child})

