#!/usr/bin/env python3
"""Read-only v3 dry-run verification; no publishing, no network, no API activation.
"""
import argparse,base64,hashlib,importlib.util,json,os,re,subprocess
from collections import defaultdict
from pathlib import Path
from itosm_codec import MAX_LOGICAL,MAX_REMOTE
from shapely.geometry import box
from shapely.ops import unary_union
import math
base=Path(__file__).resolve().parent.parent/'publish-country-maps.py'
spec=importlib.util.spec_from_file_location('legacy_publisher',base)
v1=importlib.util.module_from_spec(spec);spec.loader.exec_module(v1)
REPO=v1.REPO;require=v1.require;sha=v1.sha
from europe_plan import PINS,validate
from release_shards import validate_shards,MAX_PACKAGES_PER_RELEASE,canonical_file
from surface_relations import QUARANTINED_BG,QUARANTINED_BG_SOURCE
PILOTS={k:(v[0],v[4],v[5]) for k,v in PINS.items()}
def stage(root,pin):
    country=pin['country'];require(country in PILOTS and pin['date']=='2026-12-29','Pilot country/date invalid');slug,lon,lat=PILOTS[country]
    require(pin['sourceURL']=='https://download.geofabrik.de/europe/'+slug+'/'+slug+'-261229.osm.pbf' and re.fullmatch(r'[a-f0-9]{64}',pin['sourceSHA256']) and re.fullmatch(r'[a-f0-9]{64}',pin['polySHA256']) and re.fullmatch(r'[a-f0-9]{32}',pin['officialMD5']) and re.fullmatch(r'2026-12-29T\d{2}:\d{2}:\d{2}Z',pin['timestamp']),'Source pin invalid')
    validate(pin)
    TAG=re.compile('karten-2026-12-29-'+country.lower()+r'-surface-mp-v1-merged-compact-\d{2}')
    root=root.resolve();m=json.loads((root/'manifest-v3-staging.json').read_text());s=json.loads((root/'summary.json').read_text());c=json.loads((root/'compact_conversion.json').read_text());a=json.loads((root/'grouped-source-audit.json').read_text());original=json.loads((root/'grouped-source-manifest.json').read_text())
    require(m['version']==1 and m['kartenformat']==3 and m['veroeffentlicht'] is False and c['public'] is False and c['exactRoundtrip'] and s['prepared'] and s['country']==country and s['grouped'],'V3-Staging unvollständig')
    require(s['source']['parent_sha256']==pin['sourceSHA256'] and s['source']['coverage_sha256']==pin['polySHA256'] and s['source']['zeitstand']==pin['timestamp'] and s['source']['parent_url']==pin['sourceURL'],'Pinned source mismatch')
    require(c['manifestSHA256']==sha(root/'manifest-v3-staging.json') and c['sourceAuditSHA256']==sha(root/'grouped-source-audit.json') and c['sourceManifestSHA256']==sha(root/'grouped-source-manifest.json') and a['mergedManifestSHA256']==c['sourceManifestSHA256'],'V3-Auditbindung falsch')
    wa=a.get('surfaceAudit',{});require(wa==c.get('surfaceAudit') and wa.get('exactSourceClosure') is True and wa.get('exactTileCoverage') is True and wa.get('edition')=='surface-mp-v1' and wa.get('sourceSHA256')==s['source']['parent_sha256'] and type(wa.get('waterRelations')) is int and wa['waterRelations']>=0,'Source-water audit binding failed')
    require(a['exactPartition'] and a['exactOSMUnion'] and a['geometryCoverageVerified'] and a['audited']==s['count']==len(m['pakete'])==len(original['pakete']) and s['sizeBlocked']==0 and s['worst3x3SourceMosaicRawBytes']<=MAX_LOGICAL,'V1-Quellaudit oder Clientgrenze unzulässig')
    if wa.get('geometryComplete') is False:
        require(country=='BG' and pin['sourceSHA256']==QUARANTINED_BG_SOURCE,'Unresolved geometry not approved for this source')
        q=wa['unresolvedGeometry'];require(len(q)==len(QUARANTINED_BG) and {x['relation'] for x in q}==set(QUARANTINED_BG),'Unresolved inventory mismatch')
        require(all(x['closureFingerprint']==QUARANTINED_BG[x['relation']][0] and x['reason']==QUARANTINED_BG[x['relation']][1] and x['rawRecordsRetained'] is True and x['geometryStatus']=='unresolved-not-rendered' and x['sourceSHA256']==QUARANTINED_BG_SOURCE and x['affectedCells'] for x in q),'Unresolved provenance invalid')
        for k in ('geometryComplete','unresolvedGeometry','unresolvedCoverage'):
            require(m[k]==s[k]==original[k]==wa[k],'Unresolved metadata lost during merge/compaction')
        covered=unary_union([box(*e['bbox']) for e in m['pakete']]);require(all(covered.covers(box(*cell)) for x in q for cell in x['affectedCells']),'Unresolved raw closure omitted from usable package coverage')
    else:
        require(country!='BG' or pin['sourceSHA256']!=QUARANTINED_BG_SOURCE,'Approved unresolved source metadata missing')
    expected_shards=validate_shards(country,m['pakete'])
    old={x['file']:x for x in original['pakete']};groups=defaultdict(list);names=set();ncompact=0
    for e in m['pakete']:
        require(e['file']==canonical_file(country,e['bbox'],PINS[country][2],PINS[country][3]) and TAG.fullmatch(e['releaseTag']) and e['file'] not in names and e['coverage']=='full' and e['country']==country and e['compiled'] is False and 0<e['bytes']<=MAX_REMOTE,'Ungültiges V3-Asset')
        names.add(e['file'])
        a=e['file'].replace('.osm.itosm2.gz','.osm.json.gz');o=old.pop(a,None);require(o is not None,'V1-Ursprung fehlt')
        require(all(e[k]==o[k] for k in ('bbox','snapshot','rawBytes','elements')) and e['snapshot']=={'parent_sha256':s['source']['parent_sha256'],'zeitstand':s['source']['zeitstand'],'edition':'surface-mp-v1'},'OSM-Gebiet/Snapshot/Objekte abweichend')
        if e['file'].endswith('.itosm2.gz'):
            require(e['encoding']=='itosm2' and e['decodedBytes']==o['rawBytes'] and e['legacySHA256']==o['sha256'] and e['legacyBytes']==o['bytes'],'ITOSM2-Ursprung oder Größenangabe falsch');ncompact+=1
        else:raise ValueError('Non-compact surface asset')
        p=root/'assets'/e['file'];require(p.is_file() and p.stat().st_size==e['bytes'] and sha(p)==e['sha256'],'V3-Asset beschädigt')
        groups[e['releaseTag']].append(e)
    require(not old and ncompact==c['converted'] and sum(x['bytes'] for x in original['pakete'])==c['sourceBytes'] and sum(x['bytes'] for x in m['pakete'])==c['compactBytes']==s['completeRectanglesBytes'],'V3-Gesamtbilanz abweichend')
    require({tag:len(es) for tag,es in groups.items()}==expected_shards and all(len(x)<=MAX_PACKAGES_PER_RELEASE for x in groups.values()),'Noncanonical release shard counts')
    require(ncompact==len(m['pakete']) and c['legacy']==0,'V3 all compact required')
    # Fine-grid Luxembourg: whole source union logical bound is conservative.
    require(country!='LU' or sum(e['rawBytes'] for e in original['pakete'])<=MAX_LOGICAL,'Fine-grid LU aggregate cap')
    # Whole-country and shard caps already enforced by the explicit allowlist above.
    return s,m,groups

def main(root,pinfile):
    pin=json.loads(pinfile.read_text());country=pin['country'];s,m,groups=stage(root,pin)
    slug,lon,lat=PILOTS[country];dx=4000/(111195*math.cos(lat*math.pi/180));dy=4000/111195
    covered=unary_union([box(*e['bbox']) for e in m['pakete']]);capital=covered.covers(box(lon-dx,lat-dy,lon+dx,lat+dy))
    require(s['fullFractionSourcePolygon']<=1.000000001,'Invalid coverage fraction')
    entries=[{**{k:v for k,v in e.items() if k not in ('inputs','inputRawBytes','inputBytes','inputRecords','duplicateRecordsRemoved')},'land':country,'kontinent':'EU','repository':REPO} for e in m['pakete']]
    final={**m,'veroeffentlicht':True,'edition':'surface-mp-v1','sourcePin':pin,'land':country,'kontinent':'EU','downloadBytes':s['completeRectanglesBytes'],'cacheBytes':s['completeRectanglesBytes'],'unavailableCount':s['unavailableCount'],'pakete':entries}
    # Validate exactly the candidate public manifest serialization; do not write
    # a file marked published, commit an index or touch the GitHub API.
    raw=(json.dumps(final,ensure_ascii=False,separators=(',',':'))+'\n').encode()
    require(len(raw)<=1024*1024,'V3 country manifest exceeds client bound')
    proof={'stageVerified':True,'public':False,'country':country,'sourcePin':pin,'fullFractionSourcePolygon':s['fullFractionSourcePolygon'],'capital8kmSourceCoverage':capital,'gameplayProven':False,'edition':'surface-mp-v1','assets':len(entries),'bytes':s['completeRectanglesBytes'],'excludedPartial':s['unavailableCount'],'wouldBeManifestSHA256':hashlib.sha256(raw).hexdigest(),'wouldBeManifestBytes':len(raw),'releaseTags':sorted(groups),'sourceSHA256':s['source']['parent_sha256']}
    if s.get('geometryComplete') is False:proof.update(geometryComplete=False,unresolvedGeometry=s['unresolvedGeometry'],unresolvedCoverage=s['unresolvedCoverage'])
    print('LOCAL V3 VERIFIED',json.dumps(proof,ensure_ascii=False),flush=True)
    (root/'v3-local-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--pin',required=True,type=Path);a=p.parse_args();main(a.root,a.pin)



