#!/usr/bin/env python3
"""Offline merge regression: geometry, duplicate conflict, deterministic output."""
import gzip,hashlib,importlib.util,json,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('merge',Path(__file__).with_name('merge-rectangles.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class TestMerge(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.snapshot={'parent_sha256':'0'*64,'zeitstand':'2026-12-29T21:22:51Z'}
        self.node={'type':'node','id':42,'lon':15.1,'lat':47.1,'tags':{'public_transport':'platform'}}
        self.way={'type':'way','id':13,'nodes':[42],'tags':{'highway':'service'}}
    def tearDown(self):self.temp.cleanup()
    def entry(self,name,bbox,objects,snapshot=None):
        data={'bounds':bbox,'quelle':self.snapshot,'elements':objects}
        raw=m.compact(data);p=self.root/name;p.write_bytes(gzip.compress(raw,mtime=0))
        return {'file':name,'sha256':m.sha(p),'bytes':p.stat().st_size,'bbox':bbox,'rawBytes':len(raw),'snapshot':snapshot or self.snapshot}
    def test_exact_union_and_duplicates(self):
        a=self.entry('a',[15.,47.,15.1,47.1],[self.node,self.way]);b=self.entry('b',[15.1,47.,15.2,47.1],[self.node])
        out=self.root/'merged';r=m.merge(self.root,[a,b],out)
        d=json.loads(gzip.decompress(out.read_bytes()));self.assertEqual(d['elements'],[self.node,self.way]);self.assertEqual(r['duplicateRecordsRemoved'],1)
        out2=self.root/'merged2';m.merge(self.root,[a,b],out2);self.assertEqual(m.sha(out),m.sha(out2))
    def test_gap(self):
        a=self.entry('a',[15.,47.,15.1,47.1],[self.node]);b=self.entry('b',[15.2,47.,15.3,47.1],[self.node])
        with self.assertRaises(ValueError):m.merge(self.root,[a,b],self.root/'bad')
    def test_conflict_id(self):
        a=self.entry('a',[15.,47.,15.1,47.1],[self.node]);b=self.entry('b',[15.1,47.,15.2,47.1],[{**self.node,'lon':15.2}])
        with self.assertRaises(ValueError):m.merge(self.root,[a,b],self.root/'bad')
    def test_snapshot(self):
        a=self.entry('a',[15.,47.,15.1,47.1],[self.node]);b=self.entry('b',[15.1,47.,15.2,47.1],[self.node],{'parent_sha256':'1'*64,'zeitstand':self.snapshot['zeitstand']})
        with self.assertRaises(ValueError):m.merge(self.root,[a,b],self.root/'bad')
    def test_adaptive(self):
        entries=[self.entry(f'{i}-{j}',[i/10,j/10,(i+1)/10,(j+1)/10],[self.node]) for i in range(4) for j in range(4)]
        self.assertEqual(len(m.groups(entries,.1,.1)),1)
        g=m.groups(entries,.1,.1,target=entries[0]['rawBytes']*4)
        self.assertEqual(len(g),4)
        self.assertEqual(sorted(e['file'] for *_,es in g for e in es),sorted(e['file'] for e in entries))
if __name__=='__main__':unittest.main()
