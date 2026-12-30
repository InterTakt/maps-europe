#!/usr/bin/env python3
"""Offline publisher regression: no gh calls, no real release."""
import base64, hashlib, importlib.util, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('publisher',Path(__file__).with_name('publish-country-maps.py'))
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
class PublisherTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/'assets').mkdir()
        self.snap={'parent_sha256':'ad5c64629e706d3a385ca2d30d9ed6f042fe2fdafbb2e13357ea297581b7c75f','zeitstand':'2026-12-29T21:22:51Z'}
        self.file='at-20261229-x0150-y0784.osm.json.gz';self.path=self.root/'assets'/self.file;self.path.write_bytes(b'example bytes')
        self.e={'file':self.file,'releaseTag':'karten-2026-12-29-at-01','coverage':'full','country':'AT','bytes':self.path.stat().st_size,'rawBytes':12,'sha256':hashlib.sha256(self.path.read_bytes()).hexdigest(),'snapshot':self.snap}
        self.s={'prepared':True,'country':'AT','tileCount':1,'count':1,'sizeBlocked':0,'source':self.snap,'completeRectanglesBytes':self.e['bytes'],'unavailableCount':0}
        self.m={'veroeffentlicht':False,'pakete':[self.e]}
        self.write()
    def tearDown(self):self.temp.cleanup()
    def write(self):
        for name,obj in [('summary.json',self.s),('manifest-v1-staging.json',self.m),('audit.json',{'audited':1})]:(self.root/name).write_text(json.dumps(obj))
    def test_dry(self):
        with patch.object(mod,'gh',side_effect=AssertionError('network')):mod.main(self.root,False)
    def test_incomplete(self):
        self.e['coverage']='partial';self.write()
        with self.assertRaises(ValueError):mod.stage(self.root)
    def test_hash(self):
        self.path.write_bytes(b'wrong')
        with self.assertRaises(ValueError):mod.stage(self.root)
    def test_wrong_env(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(ValueError):mod.main(self.root,True)
    def test_matching_remote(self):
        r={'state':'uploaded','size':self.e['bytes'],'digest':'sha256:'+self.e['sha256']}
        mod.check_remote(r,self.e)
        for key,value in [('digest',None),('size',999),('state','starter')]:
            with self.assertRaises(ValueError):mod.check_remote({**r,key:value},self.e)
    def test_resume_no_clobber(self):
        wanted={self.file:self.e};r={'name':self.file,'state':'uploaded','size':self.e['bytes'],'digest':'sha256:'+self.e['sha256']}
        with patch.object(mod,'remote_assets',return_value=[r]),patch.object(mod,'gh',side_effect=AssertionError('existing asset should not be mutated')):mod.upload(mod.REPO,self.e['releaseTag'],42,wanted,{self.file:self.path})
    def test_remote_mismatch_stops(self):
        wanted={self.file:self.e};r={'name':self.file,'state':'uploaded','size':self.e['bytes'],'digest':'sha256:'+'a'*64}
        with patch.object(mod,'remote_assets',return_value=[r]),patch.object(mod,'gh',side_effect=AssertionError('must stop')):
            with self.assertRaises(ValueError):mod.upload(mod.REPO,self.e['releaseTag'],42,wanted,{self.file:self.path})
    def test_commit_existing_same(self):
        manifest=self.root/'manifest-v1-staging.json';raw=manifest.read_bytes();ref='d'*40
        f={'type':'file','content':base64.b64encode(raw).decode()}
        with patch.object(mod,'api',side_effect=[f,{'object':{'sha':ref}},f]),patch.object(mod.subprocess,'run',side_effect=AssertionError('existing exact manifest must not rewrite')):
            self.assertEqual(mod.commit_manifest(mod.REPO,manifest),('laender/AT/manifest-v1.json',ref))
    def test_commit_conflict(self):
        manifest=self.root/'manifest-v1-staging.json';f={'type':'file','content':base64.b64encode(b'wrong').decode()}
        with patch.object(mod,'api',return_value=f),patch.object(mod.subprocess,'run',side_effect=AssertionError('must not rewrite')):
            with self.assertRaises(ValueError):mod.commit_manifest(mod.REPO,manifest)
    def test_commit_new_verified(self):
        manifest=self.root/'manifest-v1-staging.json';raw=manifest.read_bytes();ref='a'*40
        f={'type':'file','content':base64.b64encode(raw).decode()}
        with patch.object(mod,'api',side_effect=[None,f]),patch.object(mod.subprocess,'run',return_value=mod.subprocess.CompletedProcess([],0,json.dumps({'commit':{'sha':ref}}),'')) as mocked:
            self.assertEqual(mod.commit_manifest(mod.REPO,manifest),('laender/AT/manifest-v1.json',ref))
            self.assertIn('repos/InterTakt/maps-europe/contents/laender/AT/manifest-v1.json',mocked.call_args.args[0])
            self.assertEqual(json.loads(mocked.call_args.kwargs['input'])['branch'],'main')
    def test_public_existing_verified_no_mutation(self):
        wanted={self.file:self.e};r={'draft':False,'id':42};asset={'name':self.file,'state':'uploaded','size':self.e['bytes'],'digest':'sha256:'+self.e['sha256']}
        with patch.object(mod,'lookup',return_value=r),patch.object(mod,'remote_assets',return_value=[asset]),patch.object(mod,'api',side_effect=AssertionError('must not change public release')):mod.promote(mod.REPO,self.e['releaseTag'],r,wanted)
if __name__=='__main__':unittest.main()
