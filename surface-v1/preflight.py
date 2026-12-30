#!/usr/bin/env python3
"""Read-only, source-pinned audit of real water multipolygons."""
import json,sys,collections,time
from pathlib import Path
import osmium
from shapely.geometry import Polygon,MultiPolygon
from surface_relations import selected,kind,polygons
p=sys.argv[1];t=time.time();relations=[];all_kinds=collections.Counter();wids=set();nids=set()
for r in osmium.FileProcessor(p,osmium.osm.RELATION):
    tags=dict(r.tags)
    if not selected(tags):continue
    all_kinds[kind(tags) or 'other']+=1
    if kind(tags)!='wasser':continue
    d={'id':r.id,'tags':tags,'members':[{'type':{'n':'node','w':'way','r':'relation'}[m.type],'ref':m.ref,'role':m.role} for m in r.members]}
    relations.append(d);wids.update(m['ref'] for m in d['members'] if m['type']=='way');nids.update(m['ref'] for m in d['members'] if m['type']=='node')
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
fail=[];valid=[];special={};errors=collections.Counter()
for r in relations:
    try:
        pp=polygons(r,ways,nodes);shapes=[Polygon(x['outer'],x['inner']) for x in pp];g=shapes[0] if len(shapes)==1 else MultiPolygon(shapes)
        if g.is_empty or not g.is_valid:raise ValueError('invalid shapely topology')
        valid.append(r['id'])
        if r['id'] in (65901,32484):special[r['id']]={'parts':len(pp),'outer_nodes':sum(len(x['outer']) for x in pp),'holes':sum(len(x['inner']) for x in pp),'bounds':g.bounds}
    except (ValueError,KeyError) as e:
        msg=str(e);errors[msg.split(' '+str(r['id']))[0].split(' ')[0]]+=1;fail.append({'id':r['id'],'tags':r['tags'],'error':msg})
result={'all_relation_types':dict(all_kinds),'water_relations':len(relations),'valid':len(valid),'invalid':len(fail),'errors':dict(errors),'special':special,'failures':fail,'elapsed':round(time.time()-t)}
summary={k:v for k,v in result.items() if k!='failures'}
print(json.dumps(summary,ensure_ascii=False),flush=True)
print('Invalid examples:',json.dumps(fail[:20],ensure_ascii=False),flush=True)
Path('water-preflight.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
Path('water-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
assert len(relations)>0 and 65901 in special and 32484 in special, 'Known Vienna rivers must be present in pinned source and geometrically valid'
