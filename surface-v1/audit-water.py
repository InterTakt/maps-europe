#!/usr/bin/env python3
"""Independent staged asset audit. Does not publish or modify data."""
import argparse,array,gzip,hashlib,json,math,sys,tempfile
from pathlib import Path
import numpy as np
from shapely.geometry import shape,box
from surface_plan import plan_water,expected_tile,canonical,digest,EDITION
TYPES={'node':0,'way':1,'relation':2}
def audit(root,pbf):
    root=Path(root);manifest=json.loads((root/'manifest-v1-staging.json').read_text());summary=json.loads((root/'summary.json').read_text());partial=json.loads((root/'unavailable.json').read_text());poly=shape(json.loads((root/'coverage.geojson').read_text()));assert manifest['veroeffentlicht'] is False
    entries=manifest['pakete'];all_entries=entries+partial;assert len(all_entries)==summary['tileCount'];assert len({x['file'] for x in all_entries})==len(all_entries)
    water=plan_water(pbf,all_entries,require_at=summary['country']=='AT');assert water['proof']==summary['surfacePlan'] and digest(pbf)==summary['source']['parent_sha256']
    surface_checked=0;surface_tiles=0
    tcounts={k:0 for k in TYPES};overlap_pairs=0;max_cells=[];cells={};unique=[]
    with tempfile.TemporaryDirectory(prefix='audit-',dir=root) as tmp:
        idx=Path(tmp)/'ids.u64'
        with idx.open('wb') as out:
            for k,e in enumerate(all_entries):
                path=root/'assets'/e['file'];assert path.is_file() and path.stat().st_size==e['bytes'] and hashlib.sha256(path.read_bytes()).hexdigest()==e['sha256']
                raw=gzip.decompress(path.read_bytes());assert len(raw)==e['rawBytes'];d=json.loads(raw);assert d['bounds']==e['bbox'];assert d['quelle']['parent_sha256']==e['snapshot']['parent_sha256'];assert d['quelle']['zeitstand']==e['snapshot']['zeitstand'];assert d['quelle']['lizenz']=='ODbL 1.0';assert d['quelle']['edition']==e['snapshot']['edition']==EDITION
                expected=expected_tile(water,k);actual=set();surface_tiles+=bool(expected)
                nodes=set();ids=set();counts={t:0 for t in TYPES};required=set();packed=array.array('Q')
                for obj in d['elements']:
                    typ,ident=obj['type'],obj['id'];assert type(ident) is int and 0<ident<2**53; t=TYPES[typ];key=(ident<<2)|t;assert key not in ids; ids.add(key);counts[typ]+=1;packed.append(key)
                    allowed={'type','id','tags'}|({'lon','lat'} if typ=='node' else {'nodes'} if typ=='way' else {'members'})
                    assert set(obj)==allowed and isinstance(obj['tags'],dict) and all(isinstance(k,str) and isinstance(v,str) for k,v in obj['tags'].items())
                    k2=(typ,ident)
                    if k2 in expected:
                        assert canonical(obj)==canonical(expected[k2]),(e['file'],'changed original water member',k2);actual.add(k2)
                    if typ=='relation' and ident in water['relations']:assert k2 in expected,(e['file'],'unexpected source relation coverage',ident)
                    if typ=='node':
                        assert math.isfinite(obj['lon']) and math.isfinite(obj['lat']); nodes.add(ident)
                    elif typ=='way':required.update(obj['nodes'])
                    else:
                        assert obj['tags'].get('public_transport') in ['stop_area','stop_area_group'] or (typ,ident) in expected
                        assert all(set(m)=={'type','ref','role'} and m['type'] in TYPES and type(m['ref']) is int for m in obj['members'])
                assert actual==set(expected),(e['file'],'missing source water closure',list(set(expected)-actual)[:10]);surface_checked+=len(actual)
                assert required<=nodes, (e['file'],'incomplete way nodes');assert counts==e['counts'] and len(d['elements'])==e['elements']
                if e['coverage']=='full':assert poly.covers(box(*e['bbox']))
                else:assert not poly.covers(box(*e['bbox']))
                for kind,n in counts.items():tcounts[kind]+=n
                packed.tofile(out)
                if e['coverage']=='full':cells[tuple(e['bbox'][:2])]=e
                if k%100==0:print('AUDIT',k+1,'/',len(all_entries),flush=True)
        n=sum(tcounts.values());arr=np.memmap(idx,dtype='<u8',shape=(n,),mode='r+');arr.sort()
        cut_size=1_000_000;ucounts={t:0 for t in TYPES};last=None
        for i in range(0,n,cut_size):
            v=arr[i:min(n,i+cut_size)];keep=np.empty(len(v),dtype=bool)
            if not len(v):continue
            keep[0]=(int(v[0])!=last);keep[1:]=v[1:]!=v[:-1];unique_types=v[keep]&3;count=np.bincount(unique_types.astype(np.int8),minlength=3)
            for kind,t in TYPES.items():ucounts[kind]+=int(count[t])
            last=int(v[-1])
        del arr
    # Worst 3x3 mosaic of smaller-than-eight-km raw cells (full entries).
    # This is conservative: request only needs exact coverage, but three in
    # each direction are possible because previous planStart uses 8 km.
    dx,dy=summary['gridDegrees'];xy={(round(k[0]/dx),round(k[1]/dy)):v for k,v in cells.items()}
    max_raw=max((sum(xy.get((i+x,j+y),{}).get('rawBytes',0) for x in [0,1,2] for y in [0,1,2]),(i,j)) for i,j in xy)
    max_raw2=max((sum(xy.get((i+x,j+y),{}).get('rawBytes',0) for x in [0,1] for y in [0,1]),(i,j)) for i,j in xy)
    result={'audited':len(all_entries),'surfaceAudit':{**water['proof'],'exactSourceClosure':True,'exactTileCoverage':True,'tileObjectMemberships':surface_checked,'tilesWithWater':surface_tiles},'totalRecords':tcounts,'uniqueRecords':ucounts,'duplicateRecords':{k:tcounts[k]-ucounts[k] for k in TYPES},'duplicatePercentage':{k:100*(tcounts[k]-ucounts[k])/tcounts[k] if tcounts[k] else 0 for k in TYPES},'worst3x3RawBytes':max_raw[0],'worst3x3Cell':max_raw[1],'worst2x2RawBytes':max_raw2[0],'worst2x2Cell':max_raw2[1]}
    (root/'audit.json').write_text(json.dumps(result,indent=2)+'\n');print('PASS',json.dumps(result,ensure_ascii=False),flush=True)
    return result
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root');p.add_argument('--pbf',type=Path,required=True);a=p.parse_args();audit(a.root,a.pbf)

