"""Offline v2 pipeline fixture. Synthetic data only in temp dirs; no real release."""
import hashlib,gzip,importlib.util,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from test_itosm_codec import example
from itosm_codec import compact
def module(name,file):
    s=importlib.util.spec_from_file_location(name,Path(__file__).with_name(file));m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
stage=module('cstage','compact-country-stage.py');pub=module('pubv2','publish-country-maps-v2.py')
PIN='ad5c64629e706d3a385ca2d30d9ed6f042fe2fdafbb2e13357ea297581b7c75f'
class V2(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.src=self.root/'source';self.src.mkdir();(self.src/'assets').mkdir()
        d=example();d['quelle']['parent_sha256']=PIN;d['elements']=[{'type':'node','id':i,'lon':6.01+i/10_000_000,'lat':47.01,'tags':{'name':'Same Unicode Österreich'}} for i in range(1,1000)]
        # Native OSM precision exact, no arithmetic floating excess.
        for e in d['elements']:e['lon']=round(e['lon'],7)
        raw=compact(d);f=self.src/'assets'/'at-20261229-x0150-y0784-2x1.osm.json.gz';f.write_bytes(gzip.compress(raw,mtime=0))
        e={'file':f.name,'bytes':f.stat().st_size,'sha256':stage.sha(f),'rawBytes':len(raw),'elements':len(d['elements']),'bbox':d['bounds'],'snapshot':{k:d['quelle'][k] for k in ('parent_sha256','zeitstand')},'releaseTag':'karten-2026-12-29-at-merged-01','coverage':'full','country':'AT','compiled':False,'lizenz':'ODbL-1.0','quelle':'© OpenStreetMap-Mitwirkende; Test'}
        m={'version':1,'kartenformat':1,'veroeffentlicht':False,'pakete':[e]}
        (self.src/'manifest-v1-staging.json').write_text(json.dumps(m))
        a={'exactPartition':True,'exactOSMUnion':True,'geometryCoverageVerified':True,'mergedManifestSHA256':stage.sha(self.src/'manifest-v1-staging.json'),'audited':1}
        (self.src/'audit.json').write_text(json.dumps(a))
        s={'prepared':True,'grouped':True,'country':'AT','count':1,'source':d['quelle'],'sizeBlocked':0,'unavailableCount':0,'partialBytes':0,'worst3x3SourceMosaicRawBytes':len(raw)}
        (self.src/'summary.json').write_text(json.dumps(s))
        self.dst=self.root/'v2';stage.prepare(self.src,self.dst)
    def tearDown(self):self.temp.cleanup()
    def test_pipeline_and_dryrun(self):
        with patch.object(pub.v1,'gh',side_effect=AssertionError('network forbidden')):pub.main(self.dst,False)
        s,m,g=pub.stage(self.dst);self.assertEqual(m['kartenformat'],2);self.assertEqual(s['compactConverted'],1)
    def test_bad_asset(self):
        f=next((self.dst/'assets').iterdir());f.write_bytes(b'bad')
        with self.assertRaises(ValueError):pub.stage(self.dst)
    def test_bad_proof(self):
        f=self.dst/'grouped-source-audit.json';f.write_text('{}')
        with self.assertRaises((ValueError,KeyError)):pub.stage(self.dst)
    def test_publish_wrong_env(self):
        with patch.dict(os.environ,{},clear=True),patch.object(pub.v1,'gh',side_effect=AssertionError('network forbidden')):
            with self.assertRaises(ValueError):pub.main(self.dst,True)
if __name__=='__main__':unittest.main()
