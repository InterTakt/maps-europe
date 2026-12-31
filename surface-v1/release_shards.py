"""Bounded deterministic release sharding for verified immutable map payloads."""
import re,math
MAX_PACKAGES_PER_RELEASE=300
# Only explicitly reviewed countries may exceed the original whole-country cap.
# Still at most three release shards and 900 map assets in this batch.
COUNTRY_CAPS={'HR':900,'LT':900,'IS':900,'MD':900,'BG':900,'SK':900}
def require(ok,msg):
    if not ok:raise ValueError(msg)
def country_cap(country):
    require(isinstance(country,str) and re.fullmatch(r'[A-Z]{2}',country),'Invalid country')
    return COUNTRY_CAPS.get(country,300)
def release_tag(country,index):
    require(type(index) is int and 0<=index<country_cap(country),'Country package cap')
    return f'karten-2026-12-29-{country.lower()}-surface-mp-v1-merged-compact-{index//MAX_PACKAGES_PER_RELEASE+1:02d}'
def validate_shards(country,entries):
    require(isinstance(entries,list) and 0<len(entries)<=country_cap(country),'Country package cap')
    names=set();counts={}
    for i,e in enumerate(entries):
        name=e.get('file');tag=e.get('releaseTag')
        require(isinstance(name,str) and name not in names and tag==release_tag(country,i),'Duplicate or noncanonical shard assignment')
        names.add(name);counts[tag]=counts.get(tag,0)+1
    require(all(0<n<=MAX_PACKAGES_PER_RELEASE for n in counts.values()) and len(counts)<=3,'Release shard cap')
    return counts

def canonical_file(country,bbox,dx,dy):
    """Exact source integer grid name, including signed west/south indexes."""
    country_cap(country)
    scale=10_000_000
    require(isinstance(bbox,list) and len(bbox)==4 and all(type(v) in (int,float) and math.isfinite(v) for v in bbox),'Invalid bbox')
    require(type(dx) in (int,float) and type(dy) in (int,float) and math.isfinite(dx) and math.isfinite(dy) and dx>0 and dy>0,'Invalid grid')
    def native(v):
        n=round(v*scale);require(abs(v*scale-n)<=1e-5,'Off native coordinate grid');return n
    gx,gy=native(dx),native(dy);require(gx>0 and gy>0,'Invalid native grid')
    w,s,e,n=map(native,bbox)
    require(-180*scale<=w<e<=180*scale and -90*scale<=s<n<=90*scale,'BBox out of geographic bounds')
    require(w%gx==e%gx==s%gy==n%gy==0,'BBox not aligned to source grid')
    x,y=w//gx,s//gy;nx,ny=(e-w)//gx,(n-s)//gy
    require(1<=nx<=4 and 1<=ny<=4,'Invalid source merge dimensions')
    return f'{country.lower()}-20261229-surface-mp-v1-x{x:04d}-y{y:04d}-{nx}x{ny}.osm.itosm2.gz'

