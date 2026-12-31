#!/usr/bin/env python3
"""Source-exact water multipolygon closure and per-cell coverage, no OSM synthesis."""
import hashlib,json,collections,time
from pathlib import Path
import osmium
from shapely.geometry import Polygon,MultiPolygon,box,Point
from shapely.strtree import STRtree
from shapely import make_valid
from shapely.ops import unary_union
from surface_relations import selected,kind,polygons,relation_members,direct_positive_self_reference,quarantined_surface,QUARANTINED_BG,QUARANTINED_BG_SOURCE
EDITION='surface-mp-v1'
def need(ok,msg):
    if not ok:raise ValueError(msg)
def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(file):
    with open(file,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def rec_rel(r):
    return {'type':'relation','id':r.id,'tags':dict(r.tags),'members':[{'type':{'n':'node','w':'way','r':'relation'}[m.type],'ref':m.ref,'role':m.role} for m in r.members]}
def closure(r,rel,ancestors=()):
    rid=r['id'];need(rid not in ancestors and len(ancestors)<12,'Cyclic/deep relation closure')
    result={rid}
    for m in r['members']:
        if m['type']=='relation':
            if not ancestors and m['ref']==rid and direct_positive_self_reference(r):continue
            need(m['ref'] in rel,'Missing nested surface relation')
            result.update(closure(rel[m['ref']],rel,ancestors+(rid,)))
    return result
def prove_duplicate_hole(outer,first,duplicate):
    """Coverage proof for exact duplicate visual negative rings, raw OSM unchanged."""
    shell=Polygon(outer);a=Polygon(first);b=Polygon(duplicate)
    need(shell.is_valid and a.is_valid and b.is_valid and a.area>0 and b.area>0,'Invalid exact duplicate hole')
    need(a.equals(b) and shell.covers(a) and shell.covers(b) and a.symmetric_difference(b).is_empty,'Duplicate hole geometry not identical or outside shell')
    # Set subtraction of equal negative areas is idempotent.
    one=shell.difference(a);both=shell.difference(a).difference(b)
    need(one.equals(both) and abs(one.area-both.area)<=max(1e-14,one.area*1e-8),'Duplicate hole set subtraction proof failed')
def area_shape(parts):
    # The dependency-free helper accepts exactly one shared OSM vertex;
    # prove actual whole-hole containment (not merely the point list).
    for p in parts:
        outer_vertices=set(map(tuple,p['outer'][:-1]))
        for ring in p['inner']:
            shared=outer_vertices & set(map(tuple,ring[:-1]))
            if not shared:continue
            shell=Polygon(p['outer']);hole=Polygon(ring)
            need(len(shared)==1 and shell.is_valid and hole.is_valid and shell.covers(hole) and hole.difference(shell).is_empty,'Invalid touching water hole')
            boundary=hole.boundary.intersection(shell.boundary)
            need(boundary.geom_type=='Point' and boundary.equals(Point(next(iter(shared)))),'Water hole boundary is not exactly one shared point')
    shapes=[Polygon(p['outer'],p['inner']) for p in parts];g=shapes[0] if len(shapes)==1 else MultiPolygon(shapes)
    need(not g.is_empty,'Empty water source geometry')
    repaired=False
    if not g.is_valid:
        fixed=make_valid(g,method='linework')
        def areas(v):
            if v.geom_type=='Polygon':return [v]
            if v.geom_type in ('MultiPolygon','GeometryCollection'):return [p for a in v.geoms for p in areas(a)]
            return []
        pieces=areas(fixed);need(bool(pieces),'No polygonal area after linework normalization')
        shape=unary_union(pieces)
        need(not shape.is_empty and shape.is_valid and shape.geom_type in ('Polygon','MultiPolygon'),'Invalid normalized water geometry')
        # Actual AT preflight validated same area for 13 self-touch lines.
        # On future datasets do not quietly change area: investigate failures.
        if abs(shape.area-g.area)>max(1e-14,g.area*1e-8):
            # GEOS linework uses alternating parity, incorrect for a redundant
            # positive outer shell wholly inside already-water area. Handle only
            # exactly proved contained valid components, never partial overlap.
            need(all(p.is_valid and not p.is_empty and p.area>0 for p in shapes),'Water normalization changes area')
            contained=set();tree=STRtree(shapes)
            for i,p in enumerate(shapes):
                for j0 in tree.query(p):
                    j=int(j0)
                    if j>=i:continue
                    q=shapes[j]
                    if p.intersection(q).area==0:continue
                    if q.covers(p):contained.add(i)
                    elif p.covers(q):contained.add(j)
                    else:raise ValueError('Water normalization changes area: partial overlapping shells')
            need(bool(contained),'Water normalization changes area')
            shape=unary_union(shapes)
            expected=sum(p.area for i,p in enumerate(shapes) if i not in contained)
            need(not shape.is_empty and shape.is_valid and shape.geom_type in ('Polygon','MultiPolygon') and abs(shape.area-expected)<=max(1e-14,expected*1e-8) and all(shape.covers(p) for p in shapes),'Contained water union failed proof')
        g=shape;repaired=True
    return g,repaired
def source_inventory(src):
    roots={};rels={}
    for r in osmium.FileProcessor(str(src),osmium.osm.RELATION):
        tags=dict(r.tags)
        if selected(tags) and kind(tags)=='wasser':roots[r.id]=rec_rel(r)
    rels.update(roots)
    for depth in range(12):
        missing={m['ref'] for r in rels.values() for m in r['members'] if m['type']=='relation'}-rels.keys()
        if not missing:break
        found={}
        for r in osmium.FileProcessor(str(src),osmium.osm.RELATION):
            if r.id in missing:found[r.id]=rec_rel(r)
        need(set(found)==missing,'Missing source child relations '+str(sorted(missing-found.keys())[:30]));rels.update(found)
    else:raise ValueError('Nested relation closure too deep')
    wids={m['ref'] for r in rels.values() for m in r['members'] if m['type']=='way'}
    nids={m['ref'] for r in rels.values() for m in r['members'] if m['type']=='node'}
    need(len(rels)<=100000 and len(wids)<=2000000,'Water relation inventory exceeds bound')
    ways={}
    for w in osmium.FileProcessor(str(src),osmium.osm.WAY):
        if w.id in wids:
            refs=[n.ref for n in w.nodes];ways[w.id]={'type':'way','id':w.id,'nodes':refs,'tags':dict(w.tags)};nids.update(refs)
    need(set(ways)==wids,'Missing water member ways')
    need(len(nids)<=4000000,'Water member node inventory exceeds bound')
    nodes={}
    for n in osmium.FileProcessor(str(src),osmium.osm.NODE):
        if n.id in nids:
            need(n.location.valid(),'Invalid water source node '+str(n.id))
            nodes[n.id]={'type':'node','id':n.id,'lon':n.location.lon,'lat':n.location.lat,'tags':dict(n.tags)}
    need(set(nodes)==nids,'Missing water source nodes')
    return roots,rels,ways,nodes
def plan_water(src,tiles,require_at=False):
    """Tiles in actual producer order. Coverage normalized only, raw records immutable.
    Entire nested child relation closure is emitted in all exact intersecting
    cells, even when a member itself has no vertex nearby.
    """
    t=time.monotonic();roots,rels,ways,nodes=source_inventory(src)
    wrefs={k:v['nodes'] for k,v in ways.items()};xy={k:(v['lon'],v['lat']) for k,v in nodes.items()}
    rectangles=[box(*r['bbox']) for r in tiles];tree=STRtree(rectangles)
    rel_targets=collections.defaultdict(set);way_targets=collections.defaultdict(set);label_targets=collections.defaultdict(set)
    per_tile=[set() for _ in tiles];repaired=[];identities=[];special={};root_cells=0;unresolved=[];source_sha=digest(src)
    for rid,r in sorted(roots.items()):
        pp=polygons(r,wrefs,xy,rels,duplicate_proof=prove_duplicate_hole)
        if not pp:
            need(source_sha==QUARANTINED_BG_SOURCE and rid in QUARANTINED_BG,'Unresolved geometry not approved for this source')
            q=quarantined_surface(r,wrefs,xy,rels,QUARANTINED_BG[rid][1]);need(q is not None,'Unresolved closure changed')
            # Bbox is only conservative raw-retention coverage, not water.
            targets={int(i) for i in tree.query(box(*q['bbox']),predicate='intersects')}
            q['affectedCells']=[list(tiles[i]['bbox']) for i in sorted(targets)]
            need(bool(targets),'Unresolved source object outside coverage')
            unresolved.append(q)
        else:
            geom,fixed=area_shape(pp)
            if direct_positive_self_reference(r):
                need(not fixed and geom.is_valid and geom.area>0,'Identity reference requires independently valid explicit area')
                identity=unary_union([geom,geom]);need(identity.equals(geom),'Identity reference changes exact area')
                identities.append(rid)
            if fixed:repaired.append(rid)
            targets={int(i) for i in tree.query(geom,predicate='intersects')}
            if rid in (65901,32484):special[str(rid)]={'targets':len(targets),'parts':len(pp),'holes':sum(len(p['inner']) for p in pp),'bounds':list(geom.bounds)}
        root_cells+=len(targets);closed=closure(r,rels)
        for ref in closed:
            rel_targets[ref].update(targets)
            for m in rels[ref]['members']:
                if m['type']=='way':way_targets[m['ref']].update(targets)
                elif m['type']=='node':label_targets[m['ref']].update(targets)
        for k in targets:per_tile[k].update(closed)
    if require_at:
        need(len(roots)==1429 and len(rels)-len(roots)==1 and len(repaired)==13,'AT pinned preflight inventory changed')
        need('65901' in special and '32484' in special and all(v['targets']>0 for v in special.values()),'Known Vienna waterways absent')
    proof={'edition':EDITION,'waterRelations':len(roots),'nestedRelations':len(rels)-len(roots),'memberWays':len(ways),'memberNodes':len(nodes),'rootCellMemberships':root_cells,'normalizedRelations':repaired,'positiveSelfReferences':identities,'special':special,'sourceSHA256':source_sha}
    if unresolved:
        need({q['relation'] for q in unresolved}==set(QUARANTINED_BG),'Approved unresolved source inventory changed')
        proof.update(geometryComplete=False,unresolvedGeometry=unresolved,unresolvedCoverage='conservative-raw-closure-bbox-not-water',validWaterGeometryRelations=len(roots)-len(unresolved))
    print('WATER PLAN',json.dumps(proof,ensure_ascii=False),'elapsed',round(time.monotonic()-t),flush=True)
    return {'roots':roots,'relations':rels,'ways':ways,'nodes':nodes,'rel_targets':rel_targets,'way_targets':way_targets,'label_targets':label_targets,'per_tile':per_tile,'proof':proof}
def expected_tile(plan,k):
    rs=plan['per_tile'][k];ws=set();ns=set()
    for r in rs:
        for m in plan['relations'][r]['members']:
            if m['type']=='way':ws.add(m['ref'])
            elif m['type']=='node':ns.add(m['ref'])
    for w in ws:ns.update(plan['ways'][w]['nodes'])
    return {('relation',r):plan['relations'][r] for r in rs}|{('way',w):plan['ways'][w] for w in ws}|{('node',n):plan['nodes'][n] for n in ns}

