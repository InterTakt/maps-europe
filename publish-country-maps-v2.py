#!/usr/bin/env python3
"""Explicit v2-only publisher adapter; no action unless --publish in approved workflow.
Uses the existing audited v1 publisher's repository-scoped draft/upload primitives.
"""
import argparse,base64,hashlib,importlib.util,json,os,re,subprocess
from collections import defaultdict
from pathlib import Path
from itosm_codec import MAX_LOGICAL,MAX_REMOTE
base=Path(__file__).with_name('publish-country-maps.py')
spec=importlib.util.spec_from_file_location('legacy_publisher',base)
v1=importlib.util.module_from_spec(spec);spec.loader.exec_module(v1)
REPO=v1.REPO;require=v1.require;sha=v1.sha
F=re.compile(r'at-\d{8}-x\d{4}-y\d{4}-[1-4]x[1-4]\.osm\.(?:json|itosm2)\.gz')
TAG=re.compile(r'karten-2026-12-29-at-merged-compact-\d{2}')
def stage(root):
    root=root.resolve();m=json.loads((root/'manifest-v2-staging.json').read_text());s=json.loads((root/'summary.json').read_text());c=json.loads((root/'compact_conversion.json').read_text());a=json.loads((root/'grouped-source-audit.json').read_text());original=json.loads((root/'grouped-source-manifest.json').read_text())
    require(m['version']==1 and m['kartenformat']==2 and m['veroeffentlicht'] is False and c['public'] is False and c['exactRoundtrip'] and s['prepared'] and s['country']=='AT' and s['grouped'],'V2-Staging unvollständig')
    require(s['source']['parent_sha256']=='ad5c64629e706d3a385ca2d30d9ed6f042fe2fdafbb2e13357ea297581b7c75f','Falscher AT-Quellhash')
    require(c['manifestSHA256']==sha(root/'manifest-v2-staging.json') and c['sourceAuditSHA256']==sha(root/'grouped-source-audit.json') and c['sourceManifestSHA256']==sha(root/'grouped-source-manifest.json') and a['mergedManifestSHA256']==c['sourceManifestSHA256'],'V2-Auditbindung falsch')
    require(a['exactPartition'] and a['exactOSMUnion'] and a['geometryCoverageVerified'] and a['audited']==s['count']==len(m['pakete'])==len(original['pakete']) and s['sizeBlocked']==0 and s['worst3x3SourceMosaicRawBytes']<=MAX_LOGICAL,'V1-Quellaudit oder Clientgrenze unzulässig')
    old={x['file']:x for x in original['pakete']};groups=defaultdict(list);names=set();ncompact=0
    for e in m['pakete']:
        require(F.fullmatch(e['file']) and TAG.fullmatch(e['releaseTag']) and e['file'] not in names and e['coverage']=='full' and e['country']=='AT' and e['compiled'] is False and 0<e['bytes']<=MAX_REMOTE,'Ungültiges V2-Asset')
        names.add(e['file'])
        a=e['file'].replace('.osm.itosm2.gz','.osm.json.gz');o=old.pop(a,None);require(o is not None,'V1-Ursprung fehlt')
        require(all(e[k]==o[k] for k in ('bbox','snapshot','rawBytes','elements')) and e['snapshot']=={'parent_sha256':s['source']['parent_sha256'],'zeitstand':s['source']['zeitstand']},'OSM-Gebiet/Snapshot/Objekte abweichend')
        if e['file'].endswith('.itosm2.gz'):
            require(e['encoding']=='itosm2' and e['decodedBytes']==o['rawBytes'] and e['legacySHA256']==o['sha256'] and e['legacyBytes']==o['bytes'] and e['bytes']<o['bytes'],'ITOSM2-Ursprung oder Größenangabe falsch');ncompact+=1
        else:require('encoding' not in e and e['sha256']==o['sha256'] and e['bytes']==o['bytes'],'Legacy-Daten abweichend')
        p=root/'assets'/e['file'];require(p.is_file() and p.stat().st_size==e['bytes'] and sha(p)==e['sha256'],'V2-Asset beschädigt')
        groups[e['releaseTag']].append(e)
    require(not old and ncompact==c['converted'] and sum(x['bytes'] for x in original['pakete'])==c['sourceBytes'] and sum(x['bytes'] for x in m['pakete'])==c['compactBytes']==s['completeRectanglesBytes'],'V2-Gesamtbilanz abweichend')
    require(all(len(x)<=900 for x in groups.values()),'Zu viele Assets/Release')
    return s,m,groups
def commit_manifest(repo,manifest):
    path='laender/AT/manifest-v2.json';endpoint=f'repos/{repo}/contents/{path}';raw=manifest.read_bytes()
    require(len(raw)<=2*1024*1024,'Länderkatalog überschreitet Clientgrenze')
    existing=v1.api(endpoint+'?ref=main',allow_missing=True)
    if existing is None:
        payload={'message':'AT ITOSM2 Kartenkatalog 2026-12-29 – verifizierte Teilabdeckung','content':base64.b64encode(raw).decode('ascii'),'branch':'main'}
        p=subprocess.run(['gh','api',endpoint,'--method','PUT','--input','-'],input=json.dumps(payload),capture_output=True,text=True)
        if p.returncode:raise RuntimeError('V2-Länderkatalog-Commit fehlgeschlagen: '+p.stderr.strip())
        ref=json.loads(p.stdout)['commit']['sha']
    else:
        require(base64.b64decode(existing['content'])==raw,'Vorhandener anderer V2-Katalog; keine unerlaubte Aktualisierung')
        ref=v1.api(f'repos/{repo}/git/ref/heads/main')['object']['sha']
    require(re.fullmatch(r'[a-f0-9]{40}',ref),'Commit SHA fehlt')
    pinned=v1.api(endpoint+'?ref='+ref);require(pinned['type']=='file' and base64.b64decode(pinned['content'])==raw,'V2-Commit-Readback falsch')
    return path,ref
def main(root,publish):
    s,m,groups=stage(root);print('LOCAL V2 VERIFIED',s['count'],'packages',s['completeRectanglesBytes'],'bytes; excluded',s['unavailableCount'],'partial',flush=True)
    if not publish:return
    require(os.getenv('GITHUB_ACTIONS')=='true' and os.getenv('GITHUB_REPOSITORY','').lower()==REPO.lower() and os.getenv('GITHUB_EVENT_NAME')=='workflow_dispatch' and os.getenv('GH_TOKEN'),'Nur manuell gestarteter Repository-Workflow mit GITHUB_TOKEN erlaubt')
    # Never edit v1 index or release assets.
    staging=root/'publisher';staging.mkdir(exist_ok=True);licence=staging/'QUELLEN-ODbL.txt';licence.write_text(v1.LICENSE+'Transportformat ITOSM2, verlustfrei; OSM-JSON rekonstruierbar.\n',encoding='utf8')
    rels={}
    for tag,es in sorted(groups.items()):
        paths={e['file']:root/'assets'/e['file'] for e in es};paths[licence.name]=licence;wanted={e['file']:e for e in es};wanted[licence.name]=v1.expected_from_file(licence)
        r=v1.draft(REPO,tag,wanted)
        if r['draft']:v1.upload(REPO,tag,r['id'],wanted,paths)
        rels[tag]=(r,wanted)
    for tag,(r,wanted) in rels.items():v1.promote(REPO,tag,r,wanted)
    entries=[{**{k:v for k,v in e.items() if k not in ('inputs','inputRawBytes','inputBytes','inputRecords','duplicateRecordsRemoved')},'land':'AT','kontinent':'EU','repository':REPO} for e in m['pakete']]
    final={**m,'veroeffentlicht':True,'land':'AT','kontinent':'EU','downloadBytes':s['completeRectanglesBytes'],'cacheBytes':s['completeRectanglesBytes'],'unavailableCount':s['unavailableCount'],'pakete':entries}
    path=staging/'manifest-v2-at.json';path.write_text(json.dumps(final,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf8')
    fn,ref=commit_manifest(REPO,path);bb=[min(e['bbox'][0] for e in entries),min(e['bbox'][1] for e in entries),max(e['bbox'][2] for e in entries),max(e['bbox'][3] for e in entries)]
    pointer={'land':'AT','kontinent':'EU','repo':'maps-europe','ref':ref,'path':fn,'sha256':sha(path),'bytes':path.stat().st_size,'datenBytes':s['completeRectanglesBytes'],'anzahl':len(entries),'bbox':bb,'abdeckung':'teilweise' if s['unavailableCount'] else 'vollstaendig'}
    print('INDEX POINTER V2',json.dumps(pointer,ensure_ascii=False),flush=True)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf8') as f:f.write('\n```json\n'+json.dumps(pointer,ensure_ascii=False,indent=2)+'\n```\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--publish',action='store_true');a=p.parse_args();main(a.root,a.publish)
