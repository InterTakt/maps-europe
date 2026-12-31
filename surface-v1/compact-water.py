#!/usr/bin/env python3
"""Convert *already audited* grouped country map assets into a v2 staging set.
No upload. No overwrite. Legacy assets fallback where compact is not smaller.
"""
import argparse,hashlib,json,shutil,re
from pathlib import Path
from release_shards import country_cap,release_tag
from itosm_codec import pack_file,read_map,declared_size,read_payload,MAGIC,MAX_LOGICAL
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def require(c,msg):
    if not c:raise ValueError(msg)
def prepare(root,out):
    root=root.resolve();out=out.resolve()
    m=json.loads((root/'manifest-v1-staging.json').read_text());s=json.loads((root/'summary.json').read_text());a=json.loads((root/'audit.json').read_text())
    require(m['veroeffentlicht'] is False and m['kartenformat']==1 and s['prepared'] and s['grouped'] and a['exactPartition'] and a['exactOSMUnion'] and a['geometryCoverageVerified'] and a['mergedManifestSHA256']==sha(root/'manifest-v1-staging.json') and a['audited']==s['count']==len(m['pakete']),'Quellmanifest oder Audit unzulässig')
    wa=a.get('surfaceAudit',{});require(wa.get('exactSourceClosure') is True and wa.get('exactTileCoverage') is True and wa.get('edition')=='surface-mp-v1' and wa.get('sourceSHA256')==s['source']['parent_sha256'],'Water audit missing')
    require(s['worst3x3SourceMosaicRawBytes']<=MAX_LOGICAL,'Logische Startmosaike überschreiten Sicherheitsgrenze')
    require(0<len(m['pakete'])<=country_cap(s['country']),'Country package cap')
    require(not out.exists(),'Ausgabe existiert');out.mkdir(parents=True);assets=out/'assets';assets.mkdir();entries=[];converted=0
    for i,e in enumerate(m['pakete']):
        require(e['compiled'] is False and e['coverage']=='full' and re.fullmatch(r'[a-z0-9-]+\.osm\.json\.gz',e['file']),'Ungültige Rohkachel')
        src=root/'assets'/e['file'];require(src.stat().st_size==e['bytes'] and sha(src)==e['sha256'],'Quellhash falsch')
        dst=assets/e['file'].replace('.osm.json.gz','.osm.itosm2.gz')
        result=pack_file(src,dst)
        require(result['bbox']==e['bbox'] and result['snapshot']==e['snapshot'] and result['elements']==e['elements'],'OSM-Gebiet/Snapshot/Objekte abweichend')
        require(result['decodedBytes']==e['rawBytes'],'Logische Länge weicht von geprüftem JSON ab')
        tag=release_tag(s['country'],i)
        # v3 client requires edition-bearing assets to be verified ITOSM2.
        require(result['snapshot'].get('edition')=='surface-mp-v1','Edition verloren')
        row={**e,**result,'releaseTag':tag,'legacySHA256':e['sha256'],'legacyBytes':e['bytes']};converted+=1
        entries.append(row);print('COMPACT VERIFIED',row['file'],e['bytes'],'→',row['bytes'],flush=True)
    require(len(entries)==len(m['pakete']),'Unvollständig')
    final={**m,'kartenformat':3,'veroeffentlicht':False,'pakete':entries}
    mp=out/'manifest-v3-staging.json';mp.write_text(json.dumps(final,ensure_ascii=False,separators=(',',':'))+'\n')
    old=sum(e['bytes'] for e in m['pakete']);new=sum(e['bytes'] for e in entries)
    proof={'sourceAuditSHA256':sha(root/'audit.json'),'sourceManifestSHA256':sha(root/'manifest-v1-staging.json'),'manifestSHA256':sha(mp),'sourceBytes':old,'compactBytes':new,'converted':converted,'legacy':len(entries)-converted,'exactRoundtrip':True,'surfaceAudit':wa,'public':False}
    (out/'compact_conversion.json').write_text(json.dumps(proof,indent=2)+'\n')
    # Preserve the grouped original provenance evidence; no original bulk files
    # are copied except individually smaller legacy fallback assets.
    shutil.copyfile(root/'audit.json',out/'grouped-source-audit.json')
    shutil.copyfile(root/'manifest-v1-staging.json',out/'grouped-source-manifest.json')
    summary={**s,'completeRectanglesBytes':new,'totalBytes':new+s['partialBytes'],'maxAssetBytes':max(e['bytes'] for e in entries),'compactConverted':converted,'compactSourceBytes':old,'compactBytes':new}
    (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    print('COMPACT STAGE PASS',json.dumps(proof),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('out',type=Path);a=p.parse_args();prepare(a.source,a.out)

