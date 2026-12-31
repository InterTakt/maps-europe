# surface_relations.py -- dependency-free reconstruction; exact OSM node IDs.
import math
SURFACE_KEYS={'natural','waterway','landuse','leisure','building','amenity','tourism'}
def selected(tags):
    return tags.get('type')=='multipolygon' and any(k in tags for k in SURFACE_KEYS)
def kind(tags):
    if tags.get('natural')=='water' or tags.get('waterway')=='riverbank' or tags.get('landuse')=='reservoir':return 'wasser'
    if tags.get('leisure') in ('park','garden','pitch','recreation_ground') or tags.get('landuse') in ('grass','forest','recreation_ground','cemetery','village_green','meadow') or tags.get('natural') in ('wood','grassland','scrub'):return 'gruen'
    if tags.get('building') and tags.get('building') not in ('no','ruins'):return 'gebaeude'
    return None
def need(test,msg):
    if not test:raise ValueError(msg)
def chains(segments):
    """Join only exact shared endpoint IDs, not geographic proximity."""
    from collections import defaultdict
    ends=defaultdict(list);remaining={};closed=[]
    for ident,refs in segments:
        need(len(refs)>=2 and ident not in remaining,'Invalid/duplicate multipolygon way')
        refs=list(refs)
        if refs[0]==refs[-1]:
            need(len(refs)>=4 and len(set(refs[:-1]))>=3,'Degenerate closed ring');closed.append(refs);continue
        remaining[ident]=refs;ends[refs[0]].append(ident);ends[refs[-1]].append(ident)
    need(all(len(ids)==2 for ids in ends.values()),'Unclosed or branching multipolygon ring')
    while remaining:
        ident=next(iter(remaining));ring=remaining.pop(ident)
        while ring[-1]!=ring[0]:
            candidates=[i for i in ends[ring[-1]] if i in remaining]
            need(len(candidates)==1,'Ambiguous multipolygon continuation')
            refs=remaining.pop(candidates[0])
            if refs[0]!=ring[-1]:refs.reverse()
            need(refs[0]==ring[-1],'Disconnected way')
            ring.extend(refs[1:])
        need(len(ring)>=4 and len(set(ring[:-1]))>=3,'Degenerate reconstructed ring')
        closed.append(ring)
    return closed
def xy_ring(refs,nodes):
    try:pts=[nodes[n] for n in refs]
    except KeyError as e:raise ValueError('Missing multipolygon node '+str(e.args[0])) from e
    need(all(len(p)==2 and all(math.isfinite(v) for v in p) for p in pts),'Invalid coordinates')
    need(pts[0]==pts[-1] and len(set(map(tuple,pts[:-1])))>=3,'Invalid closed coordinates')
    x0,y0=pts[0];area=sum((a[0]-x0)*(b[1]-y0)-(b[0]-x0)*(a[1]-y0) for a,b in zip(pts,pts[1:]))
    need(abs(area)>1e-18,'Zero-area multipolygon')
    return pts,abs(area)
def inside(p,ring):
    # Strict containment: touching an edge is not a valid unambiguous hole.
    inside_=False
    for a,b in zip(ring,ring[1:]):
        cross=(b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
        if abs(cross)<=1e-16 and min(a[0],b[0])<=p[0]<=max(a[0],b[0]) and min(a[1],b[1])<=p[1]<=max(a[1],b[1]):return False
        if (a[1]>p[1])!=(b[1]>p[1]) and p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0]:inside_=not inside_
    return inside_
def direct_positive_self_reference(relation):
    """Only one direct positive identity edge on an otherwise explicit water polygon.
    Geometry reconstruction still validates every boundary; raw records are unchanged.
    Nested, negative or repeated cycles are not normalized.
    """
    refs=[m for m in relation['members'] if m['type']=='relation']
    return (kind(relation.get('tags',{}))=='wasser' and
            relation.get('tags',{}).get('type')=='multipolygon' and
            refs==[{'type':'relation','ref':relation['id'],'role':'outer'}] and
            any(m['type']=='way' and m['role']=='outer' for m in relation['members']))
def relation_members(relation,relations=None,invert=False,ancestors=()):
    """Expand true nested multipolygon members; alternate inner/outer parity.
    The original raw relations and member roles are never mutated.
    """
    relations=relations or {}
    rid=relation['id']
    need(rid not in ancestors and len(ancestors)<12,'Cyclic or too deeply nested multipolygon')
    for m in relation['members']:
        role=m['role'];typ=m['type'];ref=m['ref']
        if typ=='node' and role in ('label','admin_centre'):
            yield m;continue
        need(role in ('outer','inner',''),'Unsupported multipolygon member role')
        reversed_role=invert ^ (role=='inner')
        if typ=='relation':
            if not ancestors and not invert and ref==rid and role=='outer' and direct_positive_self_reference(relation):
                continue
            child=relations.get(ref)
            need(child is not None and child.get('tags',{}).get('type')=='multipolygon','Missing or non-multipolygon nested relation '+str(ref))
            yield from relation_members(child,relations,reversed_role,ancestors+(rid,))
        else:
            need(typ=='way','Unsupported multipolygon member type')
            yield {'type':'way','ref':ref,'role':'inner' if reversed_role else 'outer'}

def exact_ring_key(ring):
    """Exact coordinate cycle identity only; no tolerance or simplified geometry."""
    pts=tuple(map(tuple,ring[:-1]))
    # Self-touching / repeated coordinates need separate topology proof.
    if len(set(pts))!=len(pts):return None
    j=min(range(len(pts)),key=pts.__getitem__)
    forward=pts[j:]+pts[:j];backward=(forward[0],)+tuple(reversed(forward[1:]))
    return min(forward,backward)

def _polygons(relation,ways,nodes,relations=None,duplicate_proof=None):
    outer=[];inner=[];seen=set()
    for m in relation_members(relation,relations):
        role=m['role']
        if m['type']=='node':
            need(m['ref'] in nodes,'Missing multipolygon label node');continue
        ref=m['ref'];need(ref not in seen and ref in ways,'Missing or duplicate member way '+str(ref));seen.add(ref)
        (inner if role=='inner' else outer).append((ref,ways[ref]))
    need(bool(outer),'Multipolygon has no outer ring')
    outer_refs=chains(outer)
    outer_ids=[set(r[:-1]) for r in outer_refs]
    rings=[xy_ring(r,nodes) for r in outer_refs]
    parts=[{'outer':pts,'inner':[]} for pts,_area in rings];areas=[area for _pts,area in rings]
    hole_keys=[{} for _ in parts]
    for h in chains(inner):
        pts,_=xy_ring(h,nodes)
        # Candidate outer must contain all vertices; smallest containing outer
        # assigns nested islands deterministically. Prep audit additionally
        # verifies complete polygon topology with Shapely.
        possible=[]
        for i,x in enumerate(parts):
            shared=set(h[:-1]) & outer_ids[i]
            # Permit only one EXACT shared OSM vertex; no arbitrary boundary tolerance.
            if len(shared)<=1 and all(inside(p,x['outer']) or nid in shared for nid,p in zip(h[:-1],pts[:-1])):
                possible.append(i)
        need(bool(possible),'Hole outside all outer rings')
        owner=min(possible,key=lambda i:areas[i]);key=exact_ring_key(pts)
        # Distinct source members may encode the identical negative area twice.
        # Retain ALL raw records; only avoid painting/subtracting the same exact
        # geometric hole twice within the SAME positive outer part.
        if key is not None and key in hole_keys[owner]:
            if duplicate_proof is not None:duplicate_proof(parts[owner]['outer'],hole_keys[owner][key],pts)
            continue
        if key is not None:hole_keys[owner][key]=pts
        parts[owner]['inner'].append(pts)
    return parts

# Approved, exact pinned Bulgarian invalid source records. These remain raw
# OSM objects, not reconstructed water area. Any changed closure fails closed.
QUARANTINED_BG_SOURCE='2dae82b7a282043d40e7c144d9f39f5e343aa3b7231b62d5ceafb74fb6f2c21a'
QUARANTINED_BG={
    18142180:('2281109ae30f916aa39c5b6ff8750bcfa6cce0a4d21f8053884f061a29c91dda','Hole outside all outer rings'),
    19437230:('2a2844602f40ea9684b9c031ab81d0b0881fa6b7fcb810a893acf63265588378','Multipolygon has no outer ring'),
    19437231:('5d0eab0d415824b3ce9d96a5ea156670b5df27a9e2290d2eb5cc743fe70730a0','Multipolygon has no outer ring'),
}
def quarantined_surface(relation,ways,nodes,relations=None,error=None):
    """Match the entire relation/member geometry closure, not just an ID."""
    import hashlib,json
    rid=relation['id']
    expected=QUARANTINED_BG.get(rid)
    if expected is None or error!=expected[1]:return None
    relations=relations or {}
    rs={};ws=set();ns=set()
    def visit(r,anc=()):
        i=r['id'];need(i not in anc and len(anc)<12,'Invalid quarantined closure')
        if i in rs:return
        rs[i]=r
        for m in r['members']:
            if m['type']=='relation':visit(relations[m['ref']],anc+(i,))
            elif m['type']=='way':ws.add(m['ref'])
            elif m['type']=='node':ns.add(m['ref'])
            else:raise ValueError('Invalid quarantined member')
    visit(relation)
    for w in ws:ns.update(ways[w])
    geom={'relations':[rs[r] for r in sorted(rs)],'ways':[[w,list(ways[w])] for w in sorted(ws)],'nodes':[[n,[float(v) for v in nodes[n]]] for n in sorted(ns)]}
    payload=json.dumps(geom,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    if hashlib.sha256(payload).hexdigest()!=expected[0]:return None
    coords=[p for _,p in geom['nodes']]
    return {'relation':rid,'reason':expected[1],'closureFingerprint':expected[0],'sourceSHA256':QUARANTINED_BG_SOURCE,
            'bbox':[min(p[0] for p in coords),min(p[1] for p in coords),max(p[0] for p in coords),max(p[1] for p in coords)],
            'geometryStatus':'unresolved-not-rendered','rawRecordsRetained':True}
def polygons(relation,ways,nodes,relations=None,duplicate_proof=None):
    try:return _polygons(relation,ways,nodes,relations,duplicate_proof)
    except ValueError as exc:
        # A known malformed exact closure is not drawable. The caller retains
        # and reports the raw source separately. Every other error is unchanged.
        if quarantined_surface(relation,ways,nodes,relations,str(exc)) is not None:return []
        raise

def delta_ring(pts,origin,scale=1000000):
    ints=[]
    for x,y in pts[:-1]:
        p=(round(x*scale)-origin[0],round(y*scale)-origin[1])
        if not ints or p!=ints[-1]:ints.append(p)
    if len(set(ints))<3:return None
    out=list(ints[0])
    for a,b in zip(ints,ints[1:]):out.extend((b[0]-a[0],b[1]-a[1]))
    return out

