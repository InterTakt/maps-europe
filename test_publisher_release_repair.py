#!/usr/bin/env python3
"""Offline regression for draft lookup, exact-ID uploads, retry and promotion.
All remote operations are mocked; no token, no actual GitHub writes.
"""
import base64,hashlib,importlib.util,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('publisher',Path(__file__).with_name('publish-country-maps.py'))
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
TAG='karten-2026-12-29-at-merged-compact-01'
class Repair(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.path=self.root/'test.osm.itosm2.gz';self.path.write_bytes(b'example bytes')
        self.e={'file':self.path.name,'bytes':self.path.stat().st_size,'sha256':hashlib.sha256(self.path.read_bytes()).hexdigest()}
        self.wanted={self.path.name:self.e};self.paths={self.path.name:self.path}
        self.asset={'name':self.path.name,'state':'uploaded','size':self.e['bytes'],'digest':'sha256:'+self.e['sha256']}
        self.draft={'id':42,'draft':True,'tag_name':TAG};self.public={**self.draft,'draft':False}
    def tearDown(self):self.temp.cleanup()
    def test_paginated_json(self):
        self.assertEqual(mod.pages('[{"a":1}]\n [{"b":2}]'),[[{'a':1}],[{'b':2}]])
        with self.assertRaises(ValueError):mod.pages('{"a":1}')
    def test_lookup_existing_draft_no_published_tag(self):
        with patch.object(mod,'api',return_value=[[{'tag_name':'other'}],[self.draft]]) as api:
            self.assertEqual(mod.lookup(mod.REPO,TAG),self.draft)
            self.assertEqual(api.call_args.args[0],'repos/InterTakt/maps-europe/releases?per_page=100')
            self.assertTrue(api.call_args.kwargs['paginate'])
    def test_duplicate_draft_conflict(self):
        with patch.object(mod,'api',return_value=[[self.draft,{**self.draft,'id':43}]]):
            with self.assertRaises(ValueError):mod.lookup(mod.REPO,TAG)
    def test_new_draft_returned_db_id(self):
        with patch.object(mod,'lookup',return_value=None) as lookup,patch.object(mod,'api',return_value=self.draft) as api:
            self.assertEqual(mod.draft(mod.REPO,TAG,self.wanted),self.draft)
            self.assertEqual(lookup.call_count,1);self.assertEqual(api.call_args.kwargs['method'],'POST')
            self.assertIn('draft=true',api.call_args.kwargs['fields'])
    def test_existing_draft_no_create(self):
        with patch.object(mod,'lookup',return_value=self.draft),patch.object(mod,'api',side_effect=AssertionError('no POST')):
            self.assertEqual(mod.draft(mod.REPO,TAG,self.wanted),self.draft)
    def test_upload_exact_id_no_token_in_argv(self):
        response=mod.subprocess.CompletedProcess([],0,json.dumps(self.asset)+'\n201','')
        with patch.dict(os.environ,{'GH_TOKEN':'test_token'},clear=True),patch.object(mod.subprocess,'run',return_value=response) as cmd:
            self.assertEqual(mod.upload_by_id(mod.REPO,42,self.path),self.asset)
            args=cmd.call_args.args[0];self.assertTrue(args[-1].startswith('https://uploads.github.com/repos/InterTakt/maps-europe/releases/42/assets?name='))
            self.assertNotIn('test_token',' '.join(args));self.assertNotIn('--location',args)
            self.assertIn('Authorization: Bearer test_token',cmd.call_args.kwargs['input'])
    def test_opaque_installation_token_punctuation_is_literal_header(self):
        response=mod.subprocess.CompletedProcess([],0,json.dumps(self.asset)+'\n201','')
        for token in ('ghs_a.b.c+/-_=~','opaque."\\token:with;punctuation'):
            with self.subTest(token='fixture'),patch.dict(os.environ,{'GH_TOKEN':token},clear=True),patch.object(mod.subprocess,'run',return_value=response) as cmd:
                self.assertEqual(mod.upload_by_id(mod.REPO,42,self.path),self.asset)
                args=cmd.call_args.args[0]
                self.assertIn('@-',args);self.assertNotIn('--config',args)
                self.assertNotIn(token,' '.join(args))
                self.assertEqual(cmd.call_args.kwargs['input'],'Authorization: Bearer '+token+'\n')
    def test_reject_whitespace_control_and_nonascii_before_any_upload(self):
        for token in ('','a b','a\tb','a\r\nX-Injected: yes','a\x7fb','a\u00e4'):
            with self.subTest(token='fixture'),patch.dict(os.environ,{'GH_TOKEN':token},clear=True),patch.object(mod.subprocess,'run',side_effect=AssertionError('no upload')):
                with self.assertRaisesRegex(ValueError,'Ungültiger Workflow-Token'):
                    mod.upload_by_id(mod.REPO,42,self.path)
    def test_upload_recovered_after_transport_failure(self):
        state={self.path.name:self.asset}
        with patch.object(mod,'asset_map',side_effect=[{},state,state]),patch.object(mod,'upload_by_id',side_effect=mod.RemoteError('network',0,True)) as put,patch.object(mod.time,'sleep'):
            mod.upload(mod.REPO,TAG,42,self.wanted,self.paths);self.assertEqual(put.call_count,1)
    def test_upload_transient_missing_retries(self):
        state={self.path.name:self.asset}
        with patch.object(mod,'asset_map',side_effect=[{},{},state]),patch.object(mod,'upload_by_id',side_effect=[mod.RemoteError('502',502,True),self.asset]) as put,patch.object(mod.time,'sleep'):
            mod.upload(mod.REPO,TAG,42,self.wanted,self.paths);self.assertEqual(put.call_count,2)
    def test_upload_rate_limit_stops(self):
        with patch.object(mod,'asset_map',side_effect=[{},{}]),patch.object(mod,'upload_by_id',side_effect=mod.RemoteError('429',429,False)) as put:
            with self.assertRaises(mod.RemoteError):mod.upload(mod.REPO,TAG,42,self.wanted,self.paths)
            self.assertEqual(put.call_count,1)
    def test_missing_digest_rechecks(self):
        state={self.path.name:self.asset}
        with patch.object(mod,'asset_map',side_effect=[{},state]),patch.object(mod,'upload_by_id',return_value={**self.asset,'digest':None}),patch.object(mod,'remote_assets',side_effect=[[{**self.asset,'digest':None}],[self.asset]]),patch.object(mod.time,'sleep'):
            mod.upload(mod.REPO,TAG,42,self.wanted,self.paths)
    def test_empty_starter_asset_not_deleted(self):
        with patch.object(mod,'remote_assets',return_value=[{**self.asset,'state':'starter','size':0,'digest':None}]),patch.object(mod,'upload_by_id',side_effect=AssertionError('not overwrite')),patch.object(mod,'api',side_effect=AssertionError('not delete')):
            with self.assertRaises(ValueError):mod.upload(mod.REPO,TAG,42,self.wanted,self.paths)
    def test_resume_exact_asset_no_upload(self):
        with patch.object(mod,'remote_assets',return_value=[self.asset]),patch.object(mod,'upload_by_id',side_effect=AssertionError('not upload existing')):
            mod.upload(mod.REPO,TAG,42,self.wanted,self.paths)
    def test_promotion_by_id_rechecks_and_public_tag(self):
        state={self.path.name:self.asset}
        with patch.object(mod,'asset_map',side_effect=[state,state]),patch.object(mod,'api',return_value=self.public) as api,patch.object(mod,'public_lookup',side_effect=[None,self.public]),patch.object(mod.time,'sleep'):
            mod.promote(mod.REPO,TAG,self.draft,self.wanted)
            self.assertEqual(api.call_count,1);self.assertEqual(api.call_args.args[0],'repos/InterTakt/maps-europe/releases/42');self.assertEqual(api.call_args.kwargs['method'],'PATCH')
    def test_incomplete_prevents_promotion(self):
        with patch.object(mod,'asset_map',return_value={}),patch.object(mod,'api',side_effect=AssertionError('no PATCH')):
            with self.assertRaises(ValueError):mod.promote(mod.REPO,TAG,self.draft,self.wanted)
    def test_already_published_no_patch(self):
        state={self.path.name:self.asset}
        with patch.object(mod,'asset_map',side_effect=[state,state]),patch.object(mod,'api',side_effect=AssertionError('no PATCH')),patch.object(mod,'public_lookup',return_value=self.public):
            mod.promote(mod.REPO,TAG,self.public,self.wanted)
    def test_mismatch_public_id_fails(self):
        state={self.path.name:self.asset}
        with patch.object(mod,'asset_map',return_value=state),patch.object(mod,'api',return_value=self.public),patch.object(mod,'public_lookup',return_value={**self.public,'id':43}):
            with self.assertRaises(ValueError):mod.promote(mod.REPO,TAG,self.draft,self.wanted)
    def test_get_retry_only_transient(self):
        with patch.object(mod,'gh',side_effect=[mod.RemoteError('503',503,True),'[{"id":42}]']) as call,patch.object(mod.time,'sleep'):
            self.assertEqual(mod.api('repos/x/releases',paginate=True),[[{'id':42}]])
            self.assertEqual(call.call_count,2)
        with patch.object(mod,'gh',side_effect=mod.RemoteError('503',503,True)) as call:
            with self.assertRaises(mod.RemoteError):mod.api('repos/x/releases',method='POST')
            self.assertEqual(call.call_count,1)
if __name__=='__main__':unittest.main()
