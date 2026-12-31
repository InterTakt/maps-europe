import unittest
from unittest.mock import patch
from shapely.geometry import box
from surface_plan import plan_water,expected_tile,area_shape,closure,prove_duplicate_hole
from surface_relations import polygons,exact_ring_key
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


 def test_exact_shared_node_touch_and_reject_outside(self):
    nodes={1:(0,0),2:(4,0),3:(4,4),4:(0,4),5:(0,2),6:(1,1),7:(1,3),8:(-1,2),9:(0,2)}
    ways={1:[1,2,3,4,5,1],2:[5,6,7,5]}
    r={'id':1,'members':[{'type':'way','ref':1,'role':'outer'},{'type':'way','ref':2,'role':'inner'}]}
    parts=polygons(r,ways,nodes);g,fixed=area_shape(parts)
    self.assertFalse(fixed);self.assertAlmostEqual(g.area,15)
    for bad in ([5,6,8,5],[9,6,7,9],[5,6,4,5]):
        with self.assertRaises(ValueError):polygons(r,{1:ways[1],2:bad},nodes)
 def test_contained_outer_union_keeps_original_records(self):
    a={'outer':[(0,0),(4,0),(4,4),(0,4),(0,0)],'inner':[]}
    b={'outer':[(1,1),(2,1),(2,2),(1,2),(1,1)],'inner':[]}
    source=[a,b];before=repr(source)
    g,fixed=area_shape(source)
    self.assertTrue(fixed);self.assertAlmostEqual(g.area,16);self.assertEqual(repr(source),before)
 def test_partial_overlapping_shells_still_rejected(self):
    a={'outer':[(0,0),(4,0),(4,4),(0,4),(0,0)],'inner':[]}
    b={'outer':[(3,1),(5,1),(5,2),(3,2),(3,1)],'inner':[]}
    with self.assertRaises(ValueError):area_shape([a,b])
 def test_touch_with_boundary_segment_rejected(self):
    a={'outer':[(0,0),(4,0),(4,4),(0,4),(0,2),(0,0)],'inner':[[(0,2),(0,1),(1,1),(0,2)]]}
    with self.assertRaises(ValueError):area_shape([a])

 def test_exact_duplicate_negative_ring_retains_raw_members(self):
    nodes={1:(0,0),2:(4,0),3:(4,4),4:(0,4),5:(1,1),6:(2,1),7:(2,2),8:(1,2),9:(2,2),10:(2,1),11:(1,1),12:(1,2)}
    ways={1:[1,2,3,4,1],2:[5,6,7,8,5],3:[9,10,11,12,9]}
    r={'id':1,'members':[{'type':'way','ref':1,'role':'outer'},{'type':'way','ref':2,'role':'inner'},{'type':'way','ref':3,'role':'inner'}]}
    before=repr((r,ways,nodes))
    parts=polygons(r,ways,nodes,duplicate_proof=prove_duplicate_hole)
    self.assertEqual(len(parts[0]['inner']),1)
    g,fixed=area_shape(parts);self.assertFalse(fixed);self.assertAlmostEqual(g.area,15)
    self.assertEqual(repr((r,ways,nodes)),before)
    self.assertEqual(exact_ring_key(parts[0]['inner'][0]),exact_ring_key([nodes[i] for i in ways[3]]))
    near={**nodes,9:(2,2.0000001)}
    different=polygons(r,ways,near,duplicate_proof=prove_duplicate_hole)
    self.assertEqual(len(different[0]['inner']),2)
    with self.assertRaises(ValueError):area_shape(different)
 def test_duplicate_invalid_geometry_fails_source_proof(self):
    shell=[(0,0),(4,0),(4,4),(0,4),(0,0)]
    invalid=[(1,1),(3,3),(1,3),(3,1),(1,1)]
    with self.assertRaises(ValueError):prove_duplicate_hole(shell,invalid,invalid)

 def test_positive_direct_self_identity_closure_and_raw_roundtrip(self):
    root={**self.parent,'members':[{'type':'way','ref':100,'role':'outer'},{'type':'way','ref':101,'role':'outer'},{'type':'way','ref':102,'role':'inner'},{'type':'relation','ref':65901,'role':'outer'}]}
    before=repr(root)
    with patch('surface_plan.source_inventory',return_value=({65901:root},{65901:root},self.ways,self.nodes)),patch('surface_plan.digest',return_value='a'*64):
        p=plan_water('fixture',[{'bbox':[.1,.1,.2,.2]},{'bbox':[1.1,1.1,1.2,1.2]}])
    self.assertEqual(p['proof']['positiveSelfReferences'],[65901])
    self.assertEqual(p['per_tile'],[{65901},set()])
    raw=expected_tile(p,0)
    self.assertEqual(raw[('relation',65901)],root)
    self.assertEqual(repr(root),before)
    d={'bounds':[0,0,4,4],'quelle':{'art':'pbf-ausschnitt','lizenz':'ODbL 1.0','attribution':'© OpenStreetMap-Mitwirkende','parent_sha256':'a'*64,'zeitstand':'2026-12-29T00:00:00Z','edition':'surface-mp-v1'},'elements':list(raw.values())}
    self.assertEqual(decode(encode(d)),d)
    direct={**root,'members':root['members'][:-1]}
    ways={i:o['nodes'] for i,o in self.ways.items()};nodes={i:(o['lon'],o['lat']) for i,o in self.nodes.items()}
    self.assertEqual(polygons(root,ways,nodes,{65901:root}),polygons(direct,ways,nodes))
    for bad in ([*root['members'][:-1],{'type':'relation','ref':65901,'role':'inner'}],[*root['members'],root['members'][-1]],[root['members'][-1]],[root['members'][0],root['members'][-1]]):
        rr={**root,'members':bad}
        with self.assertRaises(ValueError):polygons(rr,ways,nodes,{65901:rr})
