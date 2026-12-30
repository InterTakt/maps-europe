#!/usr/bin/env python3
"""Read-only v3 dry-run verification; no publishing, no network, no API activation.
"""
import argparse,base64,hashlib,importlib.util,json,os,re,subprocess
from collections import defaultdict
from pathlib import Path
from itosm_codec import MAX_LOGICAL,MAX_REMOTE
base=Path(__file__).resolve().parent.parent/'publish-country-maps.py'
spec=importlib.util.spec_from_file_location('legacy_publisher',base)
v1=importlib.util.module_from_spec(spec);spec.loader.exec_module(v1)
REPO=v1.REPO;require=v1.require;sha=v1.sha
F=re.compile(r'at-\d{8}-surface-mp-v1-x\d{4}-y\d{4}-[1-4]x[1-4]\.osm\.itosm2\.gz')
TAG=re.compile(r'karten-2026-12-29-at-surface-mp-v1-merged-compact-\d{2}')
def stage(root):
    root=root.resolve();m=json.loads((root/'manifest-v3-staging.json').read_text());s=json.loads((root/'summary.json').read_text());c=json.loads((root/'compact_conversion.json').read_text());a=json.loads((root/'grouped-source-audit.json').read_text());original=json.loads((root/'grouped-source-manifest.json').read_text())
    require(m['version']==1 and m['kartenformat']==3 and m['veroeffentlicht'] is False and c['public'] is False and c['exactRoundtrip'] and s['prepared'] and s['country']=='AT' and s['grouped'],'V3-Staging unvollständig')
    require(s['source']['parent_sha256']=='ad5c64629e706d3a385ca2d30d9ed6f042fe2fdafbb2e13357ea297581b7c75f','Falscher AT-Quellhash')
    require(c['manifestSHA256']==sha(root/'manifest-v3-staging.json') and c['sourceAuditSHA256']==sha(root/'grouped-source-audit.json') and c['sourceManifestSHA256']==sha(root/'grouped-source-manifest.json') and a['mergedManifestSHA256']==c['sourceManifestSHA256'],'V3-Auditbindung falsch')
    wa=a.get('surfaceAudit',{});require(wa==c.get('surfaceAudit') and wa.get('exactSourceClosure') is True and wa.get('exactTileCoverage') is True and wa.get('edition')=='surface-mp-v1' and wa.get('sourceSHA256')==s['source']['parent_sha256'] and wa.get('waterRelations')==1429 and wa.get('nestedRelations')==1 and len(wa.get('normalizedRelations',[]))==13 and all(wa.get('special',{}).get(i,{}).get('targets',0)>0 for i in ('65901','32484')),'Source-water audit binding failed')
    require(a['exactPartition'] and a['exactOSMUnion'] and a['geometryCoverageVerified'] and a['audited']==s['count']==len(m['pakete'])==len(original['pakete']) and s['sizeBlocked']==0 and s['worst3x3SourceMosaicRawBytes']<=MAX_LOGICAL,'V1-Quellaudit oder Clientgrenze unzulässig')
    old={x['file']:x for x in original['pakete']};groups=defaultdict(list);names=set();ncompact=0
    for e in m['pakete']:
        require(F.fullmatch(e['file']) and TAG.fullmatch(e['releaseTag']) and e['file'] not in names and e['coverage']=='full' and e['country']=='AT' and e['compiled'] is False and 0<e['bytes']<=MAX_REMOTE,'Ungültiges V3-Asset')
        names.add(e['file'])
        a=e['file'].replace('.osm.itosm2.gz','.osm.json.gz');o=old.pop(a,None);require(o is not None,'V1-Ursprung fehlt')
        require(all(e[k]==o[k] for k in ('bbox','snapshot','rawBytes','elements')) and e['snapshot']=={'parent_sha256':s['source']['parent_sha256'],'zeitstand':s['source']['zeitstand'],'edition':'surface-mp-v1'},'OSM-Gebiet/Snapshot/Objekte abweichend')
        if e['file'].endswith('.itosm2.gz'):
            require(e['encoding']=='itosm2' and e['decodedBytes']==o['rawBytes'] and e['legacySHA256']==o['sha256'] and e['legacyBytes']==o['bytes'],'ITOSM2-Ursprung oder Größenangabe falsch');ncompact+=1
        else:raise ValueError('Non-compact surface asset')
        p=root/'assets'/e['file'];require(p.is_file() and p.stat().st_size==e['bytes'] and sha(p)==e['sha256'],'V3-Asset beschädigt')
        groups[e['releaseTag']].append(e)
    require(not old and ncompact==c['converted'] and sum(x['bytes'] for x in original['pakete'])==c['sourceBytes'] and sum(x['bytes'] for x in m['pakete'])==c['compactBytes']==s['completeRectanglesBytes'],'V3-Gesamtbilanz abweichend')
    require(all(len(x)<=900 for x in groups.values()),'Zu viele Assets/Release')
    require(ncompact==len(m['pakete']) and c['legacy']==0,'V3 all compact required')
    return s,m,groups

def main(root):
    s,m,groups=stage(root)
    entries=[{**{k:v for k,v in e.items() if k not in ('inputs','inputRawBytes','inputBytes','inputRecords','duplicateRecordsRemoved')},'land':'AT','kontinent':'EU','repository':REPO} for e in m['pakete']]
    final={**m,'veroeffentlicht':True,'edition':'surface-mp-v1','land':'AT','kontinent':'EU','downloadBytes':s['completeRectanglesBytes'],'cacheBytes':s['completeRectanglesBytes'],'unavailableCount':s['unavailableCount'],'pakete':entries}
    # Validate exactly the candidate public manifest serialization; do not write
    # a file marked published, commit an index or touch the GitHub API.
    raw=(json.dumps(final,ensure_ascii=False,separators=(',',':'))+'\n').encode()
    require(len(raw)<=2*1024*1024,'V3 country manifest exceeds client bound')
    proof={'stageVerified':True,'public':False,'edition':'surface-mp-v1','assets':len(entries),'bytes':s['completeRectanglesBytes'],'excludedPartial':s['unavailableCount'],'wouldBeManifestSHA256':hashlib.sha256(raw).hexdigest(),'wouldBeManifestBytes':len(raw),'releaseTags':sorted(groups),'sourceSHA256':s['source']['parent_sha256']}
    print('LOCAL V3 VERIFIED',json.dumps(proof,ensure_ascii=False),flush=True)
    (root/'v3-local-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();main(a.root)

