import importlib.util,io,hashlib,types,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('pilot_pin',Path(__file__).with_name('pilot-pin.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Fake:
    def __init__(self,data):self.data=data
    def open(self,*a):return io.BytesIO(self.data)
    def stat(self):return types.SimpleNamespace(st_size=len(self.data))
class Tests(unittest.TestCase):
    def setUp(self):
        self.pbf=Fake(b'PBF');self.poly=Fake(b'POLY');self.md5=hashlib.md5(b'PBF').hexdigest()+'  liechtenstein-261229.osm.pbf\n'
    def test_exact_pin(self):
        p=m.check_pin('LI',self.md5,self.pbf,self.poly,'2026-12-29T00:00:00Z')
        self.assertEqual(p['sourceSHA256'],hashlib.sha256(b'PBF').hexdigest());self.assertEqual(p['polySHA256'],hashlib.sha256(b'POLY').hexdigest());self.assertEqual(p['bytes'],3)
    def test_bad_digest(self):
        with self.assertRaises(ValueError):m.check_pin('LI','a'*32+'  liechtenstein-261229.osm.pbf',self.pbf,self.poly,'2026-12-29T00:00:00Z')
    def test_latest_rejected(self):
        with self.assertRaises(ValueError):m.check_pin('LI',self.md5.replace('261229','latest'),self.pbf,self.poly,'2026-12-29T00:00:00Z')
    def test_date_rejected(self):
        with self.assertRaises(ValueError):m.check_pin('LI',self.md5,self.pbf,self.poly,'2026-12-30T00:00:00Z')
    def test_wrong_country_rejected(self):
        with self.assertRaises(ValueError):m.check_pin('SI',self.md5,self.pbf,self.poly,'2026-12-29T00:00:00Z')

