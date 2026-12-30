#!/usr/bin/env python3
"""Read-only, source-pinned audit of real water multipolygons."""
import json,sys,collections,time
from pathlib import Path
import osmium
from shapely.geometry import Polygon,MultiPolygon
from shapely import make_valid
from shapely.ops import unary_union
from shapely.validation import explain_validity
from surface_relations import selected,kind,polygons
p=sys.argv[1];t=time.time();relations=[];all_kinds=collections.Counter();wids=set();nids=set()
for r in osmium.FileProcessor(p,osmium.osm.RELATION):
    tags=dict(r.tags)
    if not selected(tags):continue
    all_kinds[kind(tags) or 'other']+=1
    if kind(tags)!='wasser':continue
    d={'id':r.id,'tags':tags,'members':[{'type':{'n':'node','w':'way','r':'relation'}[m.type],'ref':m.ref,'role':m.role} for m in r.members]}
    relations.append(d);wids.update(m['ref'] for m in d['members'] if m['type']=='way');nids.update(m['ref'] for m in d['members'] if m['type']=='node')
# Read exact child relations in bounded passes. Do not silently flatten raw source.
relation_by_id={r['id']:r for r in relations}
for depth in range(12):
    required={m['ref'] for r in relation_by_id.values() for m in r['members'] if m['type']=='relation'}-relation_by_id.keys()
    if not required:break
    fetched={}
    for r in osmium.FileProcessor(p,osmium.osm.RELATION):
        if r.id not in required:continue
        d={'id':r.id,'tags':dict(r.tags),'members':[{'type':{'n':'node','w':'way','r':'relation'}[m.type],'ref':m.ref,'role':m.role} for m in r.members]}
        fetched[r.id]=d;wids.update(m['ref'] for m in d['members'] if m['type']=='way');nids.update(m['ref'] for m in d['members'] if m['type']=='node')
    if set(fetched)!=required:raise ValueError('Missing source child relations '+str(sorted(required-fetched.keys())[:30]))
    relation_by_id.update(fetched)
else:raise ValueError('Nested relation closure too deep')
print('NESTED RELATIONS',len(relation_by_id)-len(relations),flush=True)
print('RELATIONS',len(relations),'all selected types',dict(all_kinds),'ways',len(wids),'elapsed',round(time.time()-t),flush=True)
ways={}
for w in osmium.FileProcessor(p,osmium.osm.WAY):
    if w.id not in wids:continue
    refs=[n.ref for n in w.nodes];ways[w.id]=refs;nids.update(refs)
print('WAYS',len(ways),'of',len(wids),'nodes required',len(nids),'elapsed',round(time.time()-t),flush=True)
nodes={}
for n in osmium.FileProcessor(p,osmium.osm.NODE):
    if n.id in nids and n.location.valid():nodes[n.id]=(n.location.lon,n.location.lat)
print('NODES',len(nodes),'of',len(nids),'elapsed',round(time.time()-t),flush=True)
fail=[];valid=[];special={};errors=collections.Counter();repairs=[]
for r in relations:
    try:
        pp=polygons(r,ways,nodes,relation_by_id);shapes=[Polygon(x['outer'],x['inner']) for x in pp];g=shapes[0] if len(shapes)==1 else MultiPolygon(shapes)
        if g.is_empty:raise ValueError('empty source geometry')
        if not g.is_valid:
            reason=explain_validity(g)
            # GEOS linework polygonization preserves original edges and split intersections.
            # Only the derived render/coverage geometry is normalized; raw OSM ID/member arrays never change.
            fixed=make_valid(g,method='linework')
            def areas(v):
                if v.geom_type=='Polygon':return [v]
                if v.geom_type in ('MultiPolygon','GeometryCollection'):return [p for a in v.geoms for p in areas(a)]
                return []
            pieces=areas(fixed)
            if not pieces:raise ValueError('no polygonal area after linework normalization')
            shape=unary_union(pieces)
            if shape.is_empty or not shape.is_valid or shape.geom_type not in ('Polygon','MultiPolygon'):raise ValueError('invalid normalized polygon')
            repairs.append({'id':r['id'],'reason':reason,'original_area':g.area,'normalized_area':shape.area,'parts':len(pieces),'bounds':shape.bounds})
            g=shape
        valid.append(r['id'])
        if r['id'] in (65901,32484):special[r['id']]={'parts':len(pp),'outer_nodes':sum(len(x['outer']) for x in pp),'holes':sum(len(x['inner']) for x in pp),'bounds':g.bounds}
    except (ValueError,KeyError) as e:
        msg=str(e);errors[msg.split(' '+str(r['id']))[0].split(' ')[0]]+=1;fail.append({'id':r['id'],'tags':r['tags'],'error':msg,'nonstandard_members':[m for m in r['members'] if not (m['type']=='way' and m['role'] in ('outer','inner','')) and not (m['type']=='node' and m['role'] in ('label','admin_centre'))]})
result={'all_relation_types':dict(all_kinds),'water_relations':len(relations),'nested_relations':len(relation_by_id)-len(relations),'valid':len(valid),'invalid':len(fail),'errors':dict(errors),'special':special,'failures':fail,'repairs':repairs,'elapsed':round(time.time()-t)}
summary={k:v for k,v in result.items() if k!='failures'}
print(json.dumps(summary,ensure_ascii=False),flush=True)
print('Invalid examples:',json.dumps(fail[:20],ensure_ascii=False),flush=True)
Path('water-preflight.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
Path('water-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
assert len(relations)>0 and 65901 in special and 32484 in special, 'Known Vienna rivers must be present in pinned source and geometrically valid'
