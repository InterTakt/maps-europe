#!/usr/bin/env python3
"""Streaming InterTakt OSM country staging: bounded memory and per-asset validation.

A Geofabrik extraction polygon is not its bounding rectangle. Every intersecting
source cell is emitted, but only rectangles proved covered by that polygon are
eligible for the current game's catalog. Border assets stay staged, unavailable
until the neighbouring snapshot has been audited and the merged coverage proved.
Uses public, non-metadata PBF only. No publishing or network access.
"""
import argparse, array, gzip, hashlib, json, math, os, re, sys, time
from collections import defaultdict
from pathlib import Path
from shapely.geometry import Polygon, box, mapping
from shapely.ops import unary_union
import numpy as np
import osmium
from surface_plan import plan_water,canonical,EDITION
KEYS=('highway','railway','building','landuse','amenity','shop','office','tourism','leisure','public_transport','natural','waterway')
KS=set(KEYS); SCALE=10_000_000; MAX_COMPRESSED=96*1024**2; MAX_RAW=512*1024**2

def compact(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def sha256(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def poly(path):
    lines=iter(path.read_text().splitlines());next(lines)
    outer=[];holes=[]
    for key in lines:
        key=key.strip()
        if key=='END':break
        if not key:continue
        points=[]
        for line in lines:
            if line.strip()=='END':break
            lon,lat=map(float,line.split()); points.append((lon,lat))
        geom=Polygon(points)
        if not geom.is_valid or geom.is_empty:raise ValueError('Ungültiges .poly-Teilgebiet '+key)
        (holes if key.startswith('!') else outer).append(geom)
    geom=unary_union(outer).difference(unary_union(holes))
    if geom.is_empty or not geom.is_valid or geom.geom_type not in ('Polygon','MultiPolygon'):raise ValueError('Ungültiges Quellpolygon')
    return geom

def raster(geom,dx,dy):
    w,s,e,n=geom.bounds;xs=range(math.floor(w*SCALE/dx),math.ceil(e*SCALE/dx));ys=range(math.floor(s*SCALE/dy),math.ceil(n*SCALE/dy));tiles=[];by_cell={}
    for y in ys:
        for x in xs:
            bb=[x*dx/SCALE,y*dy/SCALE,(x+1)*dx/SCALE,(y+1)*dy/SCALE]
            b=box(*bb);intersection=geom.intersection(b)
            if intersection.area<=0:continue
            full=geom.covers(b);by_cell[x,y]=len(tiles)
            tiles.append({'x':x,'y':y,'bbox':bb,'vollstaendig':full,'sourceAreaFraction':intersection.area/b.area,'sourceArea':intersection.area})
    return tiles,by_cell

def cell_lookup(x,y,dx,dy,by_cell):
    # Coordinates are native OSM integers, so shared boundaries are exact.
    a,b=x//dx,y//dy
    indexes=[]
    for i in ((a-1,a) if x%dx==0 else (a,)):
        for j in ((b-1,b) if y%dy==0 else (b,)):
            k=by_cell.get((i,j))
            if k is not None:indexes.append(k)
    return indexes

class Sink:
    def __init__(self,path,source,bbox,spool,coverage):
        self.path=path;self.source=source;self.bbox=bbox;self.spool=spool;self.coverage=coverage
        self.file=None;self.gz=None;self.rf=None;self.buf=bytearray();self.counts={'node':0,'way':0,'relation':0};self.raw=0;self.first=True
    def start(self):
        if self.gz is not None:return
        self.file=self.path.open('wb');self.gz=gzip.GzipFile(filename='',fileobj=self.file,mode='wb',mtime=0,compresslevel=3)
        d={**self.source,'coverage':('full-rectangle' if self.coverage else 'partial-border-unusable-in-current-client')}
        p=b'{"bounds":'+compact(self.bbox)+b',"quelle":'+compact(d)+b',"elements":[';self.gz.write(p);self.raw+=len(p)
    def record(self,rec,typ):
        if self.gz is None:self.start()
        if not self.first:self.buf.append(44);self.raw+=1
        self.first=False;self.buf.extend(rec);self.raw+=len(rec);self.counts[typ]+=1
        if len(self.buf)>65536:self.gz.write(self.buf);self.buf.clear()
    def refs(self,packed):
        if self.rf is None:self.rf=self.spool.open('wb',buffering=65536)
        self.rf.write(packed)
    def close_refs(self):
        if self.rf:self.rf.close();self.rf=None
    def finish(self):
        self.start();self.gz.write(self.buf);self.gz.write(b']}');self.raw+=2;self.gz.close();self.file.close();self.buf.clear();self.gz=None
        return self.path.stat().st_size

def prepare(src,polygon,out,country,continent,source_url,width=.1,height=.06,release_tag=None):
    t0=time.monotonic();geom=poly(polygon);dx=round(width*SCALE);dy=round(height*SCALE);assert dx>0 and dy>0
    tiles,by_cell=raster(geom,dx,dy);assert len(tiles)<65536
    rd=osmium.io.Reader(str(src));h=rd.header();stamp=h.get('osmosis_replication_timestamp');rd.close()
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z',stamp or ''):raise ValueError('PBF-Zeitstand fehlt')
    parent=sha256(src);date=stamp[:10].replace('-','');tag=release_tag or 'karten-'+stamp[:10]+'-'+country.lower()+'-'+EDITION;prefix=country.lower()+'-'+date+'-'+EDITION
    if tag!='karten-'+stamp[:10]+'-'+country.lower()+'-'+EDITION:raise ValueError('Surface edition tag mismatch')
    source={'art':'pbf-ausschnitt','quelle':src.name,'parent_sha256':parent,'parent_url':source_url,'zeitstand':stamp,'lizenz':'ODbL 1.0','attribution':'© OpenStreetMap-Mitwirkende; Geofabrik-Extrakt','coverage_sha256':sha256(polygon),'edition':EDITION,'hinweis':'Auf relevante Merkmale begrenzte OSM-Quelle; keine geprüfte Hindernisvollständigkeit.'}
    if out.exists():raise ValueError('Ausgabe existiert bereits; keine Überschreibung')
    out.mkdir(parents=True);assets=out/'assets';assets.mkdir();spool=out/'refs';spool.mkdir()
    full_area=sum(x['sourceArea'] for x in tiles if x['vollstaendig']);total_area=sum(x['sourceArea'] for x in tiles)
    plan={'schema':1,'country':country,'continent':continent,'source':source,'gridDegrees':[width,height],'tileCount':len(tiles),'fullTiles':sum(x['vollstaendig'] for x in tiles),'partialTiles':sum(not x['vollstaendig'] for x in tiles),'fullFractionSourcePolygon':full_area/total_area,'prepared':False,'public':False}
    (out/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n');(out/'coverage.geojson').write_text(json.dumps(mapping(geom)))
    print('PLAN',json.dumps(plan),flush=True)
    sinks=[]
    for i,v in enumerate(tiles):
        name=f'{prefix}-x{v["x"]:04d}-y{v["y"]:04d}.osm.json.gz'
        sinks.append(Sink(assets/name,source,v['bbox'],spool/f'{i}.u64',v['vollstaendig']))
    water=plan_water(src,tiles,require_at=country=='AT');assert water['proof']['sourceSHA256']==parent
    (out/'surface-plan.json').write_text(json.dumps(water['proof'],ensure_ascii=False,indent=2)+'\n')
    pending=set(water['way_targets']);assert all(i in water['ways'] for i in pending)
    # Relation prepass, public transport membership and source-verified water closure.
    areas=[];groups=[];track_ways=set()
    for r in osmium.FileProcessor(str(src),osmium.osm.RELATION):
        tp=r.tags.get('public_transport')
        if tp not in ('stop_area','stop_area_group'):continue
        if r.id in water['relations']:raise ValueError('Water/PT relation overlap requires explicit union closure: '+str(r.id))
        members=[{'type':{'n':'node','w':'way','r':'relation'}[m.type],'ref':m.ref,'role':m.role} for m in r.members]
        d={'type':'relation','id':r.id,'members':members,'tags':dict(r.tags)}
        if tp=='stop_area':areas.append(d);track_ways.update(x['ref'] for x in members if x['type']=='way')
        else:groups.append(d)
    print('RELATIONS',len(areas),len(groups),'tracked ways',len(track_ways),flush=True)
    # Location storage in C++ uses a compact sparse memory array. Node refs per
    # tile are streamed to disk; no dict with all Austrian OSM nodes.
    processor=osmium.FileProcessor(str(src)).with_locations('sparse_mem_array').with_filter(osmium.filter.EntityFilter(osmium.osm.WAY)).with_filter(osmium.filter.KeyFilter(*KEYS))
    waytiles={};way_count=0;last=0;missing=0
    for w in processor:
        refs=[];members=set();prev=None;bad=False
        for nd in w.nodes:
            refs.append(nd.ref)
            if not nd.location.valid():bad=True;continue
            x,y=nd.location.x,nd.location.y;members.update(cell_lookup(x,y,dx,dy,by_cell));cell=(x//dx,y//dy)
            if prev is not None and cell!=prev:
                # Conservative, small over-inclusions are safe; never lose a
                # through-segment crossing a cell without an interior vertex.
                if abs(cell[0]-prev[0])+abs(cell[1]-prev[1])>1:
                    for i in range(min(cell[0],prev[0]),max(cell[0],prev[0])+1):
                        for j in range(min(cell[1],prev[1]),max(cell[1],prev[1])+1):
                            k=by_cell.get((i,j))
                            if k is not None:members.add(k)
            prev=cell
        if not members and w.id not in pending:continue
        if bad:
            # Never silently invent geometry or advertise incomplete selected ways.
            raise ValueError(f'OSM-Weg {w.id} ohne vollständige Knotenreferenzen')
        if w.id in track_ways and members:waytiles[w.id]=tuple(members)
        row={'type':'way','id':w.id,'nodes':refs,'tags':dict(w.tags)}
        if w.id in pending:
            if canonical(row)!=canonical(water['ways'][w.id]):raise ValueError('Water member way differs from source inventory')
            members.update(water['way_targets'][w.id]);pending.remove(w.id)
        rec=compact(row);packed=array.array('Q',refs).tobytes()
        if sys.byteorder!='little':raise RuntimeError('Expected little endian')
        for k in members:sinks[k].record(rec,'way');sinks[k].refs(packed)
        way_count+=1
        if way_count-last>=250000:last=way_count;print('WAYS',way_count,round(time.monotonic()-t0),flush=True)
    # Untagged/nonstandard member ways excluded by the ordinary KeyFilter.
    for ref in sorted(pending):
        row=water['ways'][ref];rec=compact(row);packed=array.array('Q',row['nodes']).tobytes()
        for k in sorted(water['way_targets'][ref]):sinks[k].record(rec,'way');sinks[k].refs(packed)
    for ref,targets in sorted(water['rel_targets'].items()):
        rec=compact(water['relations'][ref])
        for k in sorted(targets):sinks[k].record(rec,'relation')
    for ref,targets in sorted(water['label_targets'].items()):
        packed=array.array('Q',[ref]).tobytes()
        for k in sorted(targets):sinks[k].refs(packed)
    surface_proof=water['proof'];del water,pending
    locations=processor.node_location_storage;areatiles={}
    for d in areas:
        members=set()
        for m in d['members']:
            if m['type']=='node':
                try:
                    loc=locations.get(m['ref'])
                    if loc.valid():members.update(cell_lookup(loc.x,loc.y,dx,dy,by_cell))
                except KeyError:pass
            elif m['type']=='way':members.update(waytiles.get(m['ref'],()))
        if members:
            areatiles[d['id']]=tuple(members);rec=compact(d)
            for k in members:sinks[k].record(rec,'relation')
    for d in groups:
        members=set()
        for m in d['members']:
            if m['type']=='relation':members.update(areatiles.get(m['ref'],()))
        if members:
            rec=compact(d)
            for k in members:sinks[k].record(rec,'relation')
    del processor,locations,waytiles,areatiles,areas,groups,track_ways
    for sink in sinks:sink.close_refs()
    # Sort compact packed node/tile memberships, then decode in a single
    # sequential node pass. Sorting uint64 avoids Python object overhead.
    shift=max(1,(len(tiles)-1).bit_length());mask=(1<<shift)-1
    packed_refs=[];total=0
    for k,sink in enumerate(sinks):
        if sink.spool.exists():
            arr=np.unique(np.fromfile(sink.spool,dtype='<u8'))
            if len(arr) and int(arr[-1]) >= (1<<(64-shift)):raise ValueError('OSM-ID überschreitet Packgrenze')
            arr<<=np.uint64(shift);arr|=np.uint64(k);packed_refs.append(arr);total+=len(arr)
            sink.spool.unlink()
    refs=np.concatenate(packed_refs) if packed_refs else np.empty(0,dtype=np.uint64);del packed_refs;refs.sort();spool.rmdir()
    print('REQUIRED',total,'unique node/tile memberships',round(time.monotonic()-t0),flush=True)
    pos=0;next_id=int(refs[0])>>shift if total else None;last_id=-1;read=0;emitted=0
    class Nodes(osmium.SimpleHandler):
        def node(self,n):
            nonlocal pos,next_id,last_id,read,emitted
            ident=n.id;read+=1
            if ident<=last_id:raise ValueError('PBF-Knoten nicht streng sortiert')
            last_id=ident;members=set()
            if next_id is not None and ident>next_id:raise ValueError(f'Fehlender referenzierter Quellknoten {next_id}')
            while next_id is not None and ident==next_id:
                members.add(int(refs[pos])&mask);pos+=1;next_id=int(refs[pos])>>shift if pos<total else None
            tags=n.tags
            if len(tags) and any(t.k in KS for t in tags) and n.location.valid():members.update(cell_lookup(n.location.x,n.location.y,dx,dy,by_cell))
            if members:
                if not n.location.valid():raise ValueError(f'Ungültiger Quellknoten {ident}')
                rec=compact({'type':'node','id':ident,'lon':n.location.lon,'lat':n.location.lat,'tags':dict(tags)})
                for k in members:sinks[k].record(rec,'node')
                emitted+=1
            if read%5_000_000==0:print('NODES',read,'emitted',emitted,'required',pos,'elapsed',round(time.monotonic()-t0),flush=True)
    Nodes().apply_file(str(src),locations=False)
    if pos!=total:raise ValueError(f'{total-pos} fehlende Knoten-Tile-Referenzen')
    del refs;entries=[];partial=[];large=[]
    # GitHub supports at most 1000 assets per release. Stage groups of 900,
    # each label remains deterministic, even if future coverage changes.
    for k,(cell,sink) in enumerate(zip(tiles,sinks)):
        size=sink.finish();eligible=cell['vollstaendig'] and size<=MAX_COMPRESSED and sink.raw<=MAX_RAW
        row={'name':f'{country} {cell["x"]}/{cell["y"]}','file':sink.path.name,'bbox':cell['bbox'],'bytes':size,'sha256':sha256(sink.path),'snapshot':{'parent_sha256':parent,'zeitstand':stamp,'edition':EDITION},'quelle':source['attribution']+' '+source_url,'lizenz':'ODbL-1.0','compiled':False,'releaseTag':tag+f'-{k//900+1:02d}','country':country,'continent':continent,'rawBytes':sink.raw,'elements':sum(sink.counts.values()),'counts':sink.counts,'coverage':('full' if cell['vollstaendig'] else 'partial'),'sourceAreaFraction':cell['sourceAreaFraction']}
        if eligible:entries.append(row)
        else:
            row['unavailableReason']='border-coverage' if not cell['vollstaendig'] else 'size-cap';partial.append(row)
            if cell['vollstaendig']:large.append(row)
    assert len(entries)+len(partial)==len(tiles)
    final={**plan,'prepared':True,'public':False,'count':len(entries),'unavailableCount':len(partial),'completeRectanglesBytes':sum(x['bytes'] for x in entries),'partialBytes':sum(x['bytes'] for x in partial),'totalBytes':sum(x['bytes'] for x in entries+partial),'maxAssetBytes':max(x['bytes'] for x in entries+partial),'maxRawBytes':max(x['rawBytes'] for x in entries+partial),'elapsedSeconds':round(time.monotonic()-t0),'sizeBlocked':len(large),'surfacePlan':surface_proof,'coverageStatus':'partial-border-neighbours-required' if partial else 'full-source-extract'}
    manifest={'version':1,'kartenformat':1,'veroeffentlicht':False,'country':country,'continent':continent,'coverageStatus':final['coverageStatus'],'pakete':entries}
    if surface_proof.get('geometryComplete') is False:
        manifest.update(geometryComplete=False,unresolvedGeometry=surface_proof['unresolvedGeometry'],unresolvedCoverage=surface_proof['unresolvedCoverage'])
        final.update(geometryComplete=False,unresolvedGeometry=surface_proof['unresolvedGeometry'],unresolvedCoverage=surface_proof['unresolvedCoverage'])
    (out/'manifest-v1-staging.json').write_text(json.dumps(manifest,ensure_ascii=False,separators=(',',':'))+'\n')
    (out/'unavailable.json').write_text(json.dumps(partial,ensure_ascii=False,separators=(',',':'))+'\n')
    (out/'summary.json').write_text(json.dumps(final,ensure_ascii=False,indent=2)+'\n')
    print('COMPLETE',json.dumps(final,ensure_ascii=False),flush=True)
    return final
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('pbf',type=Path);p.add_argument('--poly',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--country',required=True);p.add_argument('--continent',required=True);p.add_argument('--source-url',required=True);p.add_argument('--width',type=float,default=.1);p.add_argument('--height',type=float,default=.06);p.add_argument('--release-tag');a=p.parse_args();prepare(a.pbf,a.poly,a.out,a.country,a.continent,a.source_url,a.width,a.height,a.release_tag)

