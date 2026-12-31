import importlib.util,io,hashlib,types,unittest
from pathlib import Path
from europe_plan import PINS,ORDER,BATCH2,BATCH2_BYTES,BATCH3,BATCH3_BYTES,validate
spec=importlib.util.spec_from_file_location('europe_pin',Path(__file__).with_name('europe-pin.py'));pinmod=importlib.util.module_from_spec(spec);spec.loader.exec_module(pinmod)
class Fake:
    def __init__(self,data):self.data=data
    def open(self,*a):return io.BytesIO(self.data)
    def stat(self):return types.SimpleNamespace(st_size=len(self.data))
class Tests(unittest.TestCase):
    def pin(self):
        slug,cap,dx,dy,lon,lat,md5,poly=PINS['LU'];return {'country':'LU','date':'2026-12-29','sourceURL':f'https://download.geofabrik.de/europe/{slug}/{slug}-261229.osm.pbf','polyURL':f'https://download.geofabrik.de/europe/{slug}/{slug}.poly','officialMD5':md5,'polySHA256':poly,'sourceSHA256':'a'*64,'timestamp':'2026-12-29T00:00:00Z','bytes':100,'polyBytes':100}
    def test_order(self):self.assertEqual(ORDER,('LU','ME','MK','AL'))
    def test_batch2(self):
        self.assertEqual(BATCH2,('EE','LV','BA','HR','LT'))
        for country in BATCH2:
            slug,cap,dx,dy,lon,lat,md5,poly=PINS[country]
            n,pn=BATCH2_BYTES[country]
            pin={'country':country,'date':'2026-12-29','sourceURL':f'https://download.geofabrik.de/europe/{slug}/{slug}-261229.osm.pbf','polyURL':f'https://download.geofabrik.de/europe/{slug}/{slug}.poly','officialMD5':md5,'polySHA256':poly,'sourceSHA256':'a'*64,'timestamp':'2026-12-29T21:22:51Z','bytes':n,'polyBytes':pn}
            self.assertEqual(validate(pin),PINS[country])
            for k,v in [('bytes',n-1),('bytes',n+1),('polyBytes',pn-1),('officialMD5','0'*32),('polySHA256','0'*64),('sourceURL','https://download.geofabrik.de/europe/'+slug+'-latest.osm.pbf')]:
                with self.subTest(country=country,key=k):
                    with self.assertRaises(ValueError):validate({**pin,k:v})
    def test_batch3(self):
        self.assertEqual(BATCH3,('MT','IS','MD','BG','SK'))
        for country in BATCH3:
            slug,cap,dx,dy,lon,lat,md5,poly=PINS[country];n,pn=BATCH3_BYTES[country]
            pin={'country':country,'date':'2026-12-29','sourceURL':f'https://download.geofabrik.de/europe/{slug}/{slug}-261229.osm.pbf','polyURL':f'https://download.geofabrik.de/europe/{slug}/{slug}.poly','officialMD5':md5,'polySHA256':poly,'sourceSHA256':'a'*64,'timestamp':'2026-12-29T21:22:51Z','bytes':n,'polyBytes':pn}
            self.assertEqual(validate(pin),PINS[country])
            for k,v in [('bytes',n-1),('bytes',n+1),('polyBytes',pn-1),('officialMD5','0'*32),('polySHA256','0'*64),('sourceURL','https://download.geofabrik.de/europe/'+slug+'-latest.osm.pbf')]:
                with self.subTest(country=country,key=k):
                    with self.assertRaises(ValueError):validate({**pin,k:v})
    def test_exact_xk(self):
        pin={'country':'XK','date':'2026-12-29','sourceURL':'https://download.geofabrik.de/europe/kosovo/kosovo-261229.osm.pbf','polyURL':'https://download.geofabrik.de/europe/kosovo/kosovo.poly','officialMD5':'8a86ac658fb81ad6876be611a7c5e544','polySHA256':'b4c60ac384cb1c4fd9925feeb88718a5c95aa0b9c1cd25138cfb0c7f4a034170','sourceSHA256':'2ff32293f2216c90cf88cb0deddbe2315ef086457a9626e988f19bf68bf43857','timestamp':'2026-12-29T21:22:51Z','bytes':30975226,'polyBytes':4727}
        self.assertEqual(validate(pin),PINS['XK'])
        for k,v in [('bytes',30975225),('polyBytes',4726),('sourceSHA256','a'*64),('timestamp','2026-12-29T00:00:00Z'),('officialMD5','0'*32),('polySHA256','0'*64),('sourceURL','https://download.geofabrik.de/europe/kosovo-latest.osm.pbf')]:
            with self.subTest(key=k):
                with self.assertRaises(ValueError):validate({**pin,k:v})
    def test_pin(self):self.assertEqual(validate(self.pin()),PINS['LU'])
    def test_mutations(self):
        for k,v in [('country','DE'),('date','2026-12-30'),('sourceURL','https://x/latest'),('officialMD5','b'*32),('sourceSHA256','fake'),('polySHA256','b'*64),('bytes',10**10),('timestamp','2026-12-30T00:00:00Z')]:
            with self.subTest(k=k):
                with self.assertRaises((ValueError,KeyError)):validate({**self.pin(),k:v})
    def test_actual_checksum_and_date(self):
        data=Fake(b'PBF');poly=Fake(b'POLY');md5=hashlib.md5(b'PBF').hexdigest()+'  luxembourg-261229.osm.pbf'
        p=pinmod.check_pin('LU',md5,data,poly,'2026-12-29T00:00:00Z');self.assertEqual(p['sourceSHA256'],hashlib.sha256(b'PBF').hexdigest())
        with self.assertRaises(ValueError):pinmod.check_pin('LU',md5.replace('261229','latest'),data,poly,'2026-12-29T00:00:00Z')
        with self.assertRaises(ValueError):pinmod.check_pin('LU','a'*32+'  luxembourg-261229.osm.pbf',data,poly,'2026-12-29T00:00:00Z')



