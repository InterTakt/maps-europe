#!/usr/bin/env python3
"""Merge only geometrically complete, same-snapshot source rectangles.

Existing game-compatible OSM JSON/GZIP. Preserve every original object and tag;
same type+ID must have identical contents or abort. Explicit original tile/hash
partition and independent source/merged audit. No network or publication.
"""
import argparse,gzip,hashlib,json,math,time
from pathlib import Path
from shapely.geometry import shape,box
from shapely.ops import unary_union
MAX_GZIP=96*1024**2
TARGET_RAW=120*1024**2
HARD_RAW=512*1024**2
def check(ok,msg):
    if not ok:raise ValueError(msg)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def compact(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def source_read(p,e):
    check(p.stat().st_size==e['bytes'] and sha(p)==e['sha256'],'Quellhash falsch '+p.name)
    raw=gzip.decompress(p.read_bytes())
    check(not e.get('rawBytes') or len(raw)==e['rawBytes'],'Quelldatenlänge falsch')
    d=json.loads(raw);check(d['bounds']==e['bbox'],'Quellrechteck falsch')
    return d,len(raw)
def collect(source,entries):
    items={};meta=None;raw=0;counts={'node':0,'way':0,'relation':0};total=0
    for e in entries:
        d,n=source_read(source/e['file'],e);raw+=n
        if meta is None:meta=d['quelle']
        else:check(meta==d['quelle'],'Unterschiedliche Quellidentität/Metadaten')
        for o in d['elements']:
            k=(o['type'],o['id']);total+=1
            rec=compact(o)
            if k in items:check(items[k]==rec or json.loads(items[k])==o,f'Konflikt gleicher OSM-ID {k}')
            else:items[k]=rec;counts[o['type']]+=1
    return items,meta,counts,raw,total
def bbox(entries):
    return [min(x['bbox'][0] for x in entries),min(x['bbox'][1] for x in entries),max(x['bbox'][2] for x in entries),max(x['bbox'][3] for x in entries)]
def merge(source,entries,out):
    bb=bbox(entries);geom=unary_union([box(*e['bbox']) for e in entries]);check(geom.equals(box(*bb)),'Quellrechtecke bilden keine lückenlose Fläche')
    check(len({(e['snapshot']['parent_sha256'],e['snapshot']['zeitstand'],e['snapshot'].get('edition')) for e in entries})==1 and all(e['snapshot'].get('edition')=='surface-mp-v1' for e in entries),'Snapshots/edition unterschiedlich')
    items,meta,counts,raw,total=collect(source,entries);actual=0
    prefix=b'{"bounds":'+compact(bb)+b',"quelle":'+compact(meta)+b',"elements":['
    expected=hashlib.sha256(prefix);expected_bytes=len(prefix);first=True
    for rec in items.values():
        if not first:expected.update(b',');expected_bytes+=1
        first=False;expected.update(rec);expected_bytes+=len(rec)
    expected.update(b']}');expected_bytes+=2
    # Retain exact original IDs/tags/references and order by source-record
    # first appearance. Deterministic lexicographic source entry order.
    with out.open('wb') as f,gzip.GzipFile(fileobj=f,filename='',mode='wb',mtime=0,compresslevel=5) as gz:
        gz.write(prefix);actual+=len(prefix);buf=bytearray();first=True
        for x in items.values():
            if not first:buf.append(44);actual+=1
            first=False;buf.extend(x);actual+=len(x)
            if len(buf)>=65536:gz.write(buf);buf.clear()
        gz.write(buf);gz.write(b']}');actual+=2
    check(actual<=HARD_RAW and out.stat().st_size<=MAX_GZIP,'Zu große Einzelgruppe')
    # Independent byte-for-byte readback of expected object union.
    # The digest was computed in a separate pass over *all* deduplicated
    # original records, before gzip compression; no second JSON tree needed.
    decoded=hashlib.sha256();decoded_bytes=0
    with gzip.open(out,'rb') as f:
        while chunk:=f.read(1024*1024):decoded.update(chunk);decoded_bytes+=len(chunk)
    check(decoded.hexdigest()==expected.hexdigest() and decoded_bytes==expected_bytes==actual,'Verlustfreier Roundtrip fehlgeschlagen')
    result={'bbox':bb,'bytes':out.stat().st_size,'sha256':sha(out),'rawBytes':actual,'elements':len(items),'counts':counts,'decodedSHA256':decoded.hexdigest(),'inputRawBytes':raw,'inputBytes':sum(e['bytes'] for e in entries),'inputRecords':total,'duplicateRecordsRemoved':total-len(items),'inputs':[{'file':e['file'],'sha256':e['sha256'],'bytes':e['bytes'],'bbox':e['bbox']} for e in entries]}
    print('MERGED',out.name,len(entries),'tiles',result['inputBytes'],'->',result['bytes'],'bytes',result['duplicateRecordsRemoved'],'duplicates eliminated',flush=True)
    return result
def groups(entries,dx,dy,max_side=4,target=TARGET_RAW):
    available={(round(e['bbox'][0]/dx),round(e['bbox'][1]/dy)):e for e in entries}
    check(len(available)==len(entries),'Doppelte Quellkoordinaten')
    result=[]
    dims=sorted([(w,h) for h in range(1,max_side+1) for w in range(1,max_side+1)],key=lambda t:(t[0]*t[1],min(t),-abs(t[0]-t[1])),reverse=True)
    for x,y in sorted(available,key=lambda a:(a[1],a[0])):
        if (x,y) not in available:continue
        for w,h in dims:
            cells=[(x+i,y+j) for j in range(h) for i in range(w)]
            if not all(c in available for c in cells):continue
            es=[available[c] for c in cells]
            if len(es)>1 and sum(e['rawBytes'] for e in es)>target:continue
            # Every source cell must form the same native integer grid.
            bb=bbox(es)
            if abs((bb[2]-bb[0])-w*dx)>1e-8 or abs((bb[3]-bb[1])-h*dy)>1e-8:continue
            result.append((x,y,w,h,es))
            for c in cells:del available[c]
            break
        else:raise ValueError('Keine mögliche Gruppe')
    check(not available,'Quellpartition unvollständig')
    return result
def build(root,out,target=TARGET_RAW):
    t=time.monotonic();m=json.loads((root/'manifest-v1-staging.json').read_text());s=json.loads((root/'summary.json').read_text());a=json.loads((root/'audit.json').read_text());geom=shape(json.loads((root/'coverage.geojson').read_text()))
    check(m['veroeffentlicht'] is False and s['prepared'] and a['audited']==s['tileCount'],'Quell-Audit fehlt')
    wa=a.get('surfaceAudit',{});check(wa.get('exactSourceClosure') is True and wa.get('exactTileCoverage') is True and wa.get('edition')=='surface-mp-v1' and wa.get('sourceSHA256')==s['source']['parent_sha256'],'Source-water audit fehlt')
    check(not s.get('sizeBlocked'),'Vollständige übergroße Zellen müssen vorab aufgeteilt werden')
    src=m['pakete'];g=groups(src,*s['gridDegrees'],target=target);check(not out.exists(),'Ausgabe existiert')
    out.mkdir(parents=True);assets=out/'assets';assets.mkdir();entries=[];tag=m['pakete'][0]['releaseTag'].rsplit('-',1)[0]+'-merged'
    for k,(x,y,w,h,es) in enumerate(g):
        bb=bbox(es);check(geom.covers(box(*bb)),'Gruppenrechteck nicht vollständig von Quellpolygon abgedeckt')
        prefix=es[0]['file'].split('-x',1)[0];name=f'{prefix}-x{x:04d}-y{y:04d}-{w}x{h}.osm.json.gz'
        r=merge(root/'assets',es,assets/name);e={**es[0],**r,'name':f'{s["country"]} {x}/{y} ({w}×{h})','file':name,'releaseTag':tag+f'-{k//900+1:02d}','coverage':'full','sourceAreaFraction':1.0}
        entries.append(e)
    all_refs=[x['file'] for e in entries for x in e['inputs']];check(sorted(all_refs)==sorted(x['file'] for x in src),'Quellkacheln fehlen oder doppelt')
    # Conservative worst aggregate decoded bytes of any four package intersections.
    # Grouping is not a guarantee of the current client's <=512MiB global safety;
    # explicitly report rather than silently overpromise.
    sizes=sorted((e['rawBytes'] for e in entries),reverse=True)
    dx,dy=s['gridDegrees'];owner={}
    for i,e in enumerate(entries):
        for o in e['inputs']:
            x,y=round(o['bbox'][0]/dx),round(o['bbox'][1]/dy);owner[x,y]=i
    def aggregate(x,y,n):
        indexes={owner[x+a,y+b] for a in range(n) for b in range(n) if (x+a,y+b) in owner}
        return sum(entries[i]['rawBytes'] for i in indexes)
    worst2=max((aggregate(x,y,2),(x,y)) for x,y in owner)
    worst3=max((aggregate(x,y,3),(x,y)) for x,y in owner)
    summary={**s,'count':len(entries),'unavailableCount':s['unavailableCount'],'tileCount':len(entries)+s['unavailableCount'],'originalFullTiles':len(src),'originalBytes':s['completeRectanglesBytes'],'completeRectanglesBytes':sum(e['bytes'] for e in entries),'maxAssetBytes':max(e['bytes'] for e in entries),'maxRawBytes':max(sizes),'worstFourPackageRawBytes':sum(sizes[:4]),'worst2x2SourceMosaicRawBytes':worst2[0],'worst2x2SourceMosaicCell':worst2[1],'worst3x3SourceMosaicRawBytes':worst3[0],'worst3x3SourceMosaicCell':worst3[1],'duplicateRecordsRemoved':sum(e['duplicateRecordsRemoved'] for e in entries),'elapsedMergeSeconds':round(time.monotonic()-t),'sourceAuditSHA256':sha(root/'audit.json'),'sourceManifestSHA256':sha(root/'manifest-v1-staging.json'),'grouped':True,'groupingTargetRawBytes':target,'totalBytes':sum(e['bytes'] for e in entries)+s['partialBytes']}
    manifest={**m,'pakete':entries}
    (out/'manifest-v1-staging.json').write_text(json.dumps(manifest,ensure_ascii=False,separators=(',',':'))+'\n')
    (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    proof={'audited':len(entries),'sourceAuditSHA256':summary['sourceAuditSHA256'],'sourceManifestSHA256':summary['sourceManifestSHA256'],'exactPartition':True,'exactOSMUnion':True,'geometryCoverageVerified':True,'surfaceAudit':wa,'sourceTiles':len(src),'packages':len(entries),'mergedManifestSHA256':sha(out/'manifest-v1-staging.json')}
    (out/'audit.json').write_text(json.dumps(proof,indent=2)+'\n');print('MERGE PASS',json.dumps(summary,ensure_ascii=False),flush=True)
    return summary
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('out',type=Path);p.add_argument('--target-raw-mib',type=int,default=120);a=p.parse_args();check(1<=a.target_raw_mib<=120,'Ungültige Rohdatengrenze');build(a.root,a.out,a.target_raw_mib*1024**2)

