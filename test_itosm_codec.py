import gzip,json,hashlib,copy,tempfile,unittest
from pathlib import Path
import itosm_codec as c
def example():
    return {'bounds':[6.0,47.0,6.1,47.1],'quelle':{'art':'pbf-ausschnitt','lizenz':'ODbL 1.0','attribution':'© OpenStreetMap-Mitwirkende; Test','parent_sha256':'a'*64,'zeitstand':'2026-12-29T21:22:51Z','hinweis':'Stadt Österreich – 東京'},'elements':[
        {'type':'node','id':9007199254740991,'lon':-0.0,'lat':47.0000001,'tags':{'name':'Österreich "Test"','x':'\n\u2028'}},
        {'type':'node','id':1,'lon':6,'lat':-0.0,'tags':{}},
        {'type':'way','id':2,'nodes':[9007199254740991,1,9007199254740991],'tags':{'highway':'service'}},
        {'type':'relation','id':1,'tags':{'public_transport':'stop_area'},'members':[{'type':'node','ref':1,'role':'platform'},{'type':'way','ref':2,'role':''},{'type':'relation','ref':9,'role':'区域'}]}]}
class Codec(unittest.TestCase):
    def assert_bad(self,data):
        with self.assertRaises((ValueError,UnicodeError,TypeError,KeyError)):c.decode(data)
    def test_exact(self):
        d=example();b=c.encode(d);self.assertEqual(c.compact(c.decode(b)),c.compact(d));self.assertEqual(b,c.encode(d));self.assertEqual(c.declared_size(b),len(c.compact(d)))
    def test_empty(self):
        d=example();d['elements']=[];self.assertEqual(c.decode(c.encode(d)),d)
    def test_precision(self):
        d=example();d['elements'][0]['lat']=47.000000012
        with self.assertRaises(ValueError):c.encode(d)
    def test_unknown_fields(self):
        d=example();d['elements'][0]['user']='private'
        with self.assertRaises(ValueError):c.encode(d)
    def test_id_bounds(self):
        for v in (0,-1,2**53,True,1.5):
            d=example();d['elements'][0]['id']=v
            with self.assertRaises(ValueError):c.encode(d)
    def test_missing_way(self):
        d=example();d['elements'][2]['nodes'].append(999)
        with self.assertRaises(ValueError):c.encode(d)
    def test_duplicate(self):
        d=example();d['elements'].append(copy.deepcopy(d['elements'][0]))
        with self.assertRaises(ValueError):c.encode(d)
    def test_truncation(self):
        b=c.encode(example())
        for i in [0,1,7,8,15,len(b)//2,len(b)-1]:
            self.assert_bad(b[:i])
        self.assert_bad(b+b'x')
    def test_magic(self):
        self.assert_bad(b'ITOSM1\0'+c.encode(example())[7:])
    def test_varint(self):
        self.assert_bad(c.MAGIC+b'\x80\x00')
        self.assert_bad(c.MAGIC+b'\xff'*11)
        self.assert_bad(c.MAGIC+b'\xff'*9+b'\x7f')
    def test_size_budget(self):
        b=c.encode(example())
        with self.assertRaises(ValueError):c.decode(b,c.declared_size(b)-1)
        with self.assertRaises(ValueError):c.encode(example(),10)
    def test_forged_logical_size(self):
        b=c.encode(example());r=c.Reader(b);r.p=len(c.MAGIC);n=r.uv();p=r.p
        h=bytearray(c.MAGIC);c.uv(h,n-10);h.extend(b[p:]);self.assert_bad(bytes(h))
    def test_corruption(self):
        b=bytearray(c.encode(example()));r=c.Reader(b);r.p=len(c.MAGIC);r.uv();r.block(c.MAX_META);b[r.p]^=1
        self.assert_bad(b)
    def test_bad_metadata(self):
        d=example();d['quelle']['parent_sha256']='bad'
        with self.assertRaises(ValueError):c.encode(d)
    def test_gzip_bomb_and_concat(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'bomb.gz';p.write_bytes(gzip.compress(b'x'*10000))
            with self.assertRaises(ValueError):c.read_payload(p,max_unpacked=100)
            p.write_bytes(gzip.compress(b'x'*70)+gzip.compress(b'x'*70))
            with self.assertRaises(ValueError):c.read_payload(p,max_unpacked=100)
    def test_legacy_and_compact_file(self):
        with tempfile.TemporaryDirectory() as t:
            a,b=Path(t)/'old.osm.json.gz',Path(t)/'new.osm.itosm2.gz';d=example()
            a.write_bytes(gzip.compress(c.compact(d)));info=c.pack_file(a,b)
            self.assertEqual(info['sha256'],hashlib.sha256(b.read_bytes()).hexdigest());self.assertEqual(c.compact(c.read_map(a)),c.compact(c.read_map(b)))
            with self.assertRaises(ValueError):c.pack_file(a,b)
    def test_repeated_dictionary_cost(self):
        d=example();d['elements'][3]['members']=[{'type':'node','ref':1,'role':'Z'*10000} for _ in range(100)]
        b=c.encode(d);r=c.Reader(b);r.p=len(c.MAGIC);r.uv();p=r.p
        h=bytearray(c.MAGIC);c.uv(h,100000);h.extend(b[p:]);self.assert_bad(bytes(h))
if __name__=='__main__':unittest.main()
