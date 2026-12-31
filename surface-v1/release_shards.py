"""Bounded deterministic release sharding for verified immutable map payloads."""
import re
MAX_PACKAGES_PER_RELEASE=300
# Only explicitly reviewed countries may exceed the original whole-country cap.
# Still at most three release shards and 900 map assets in this batch.
COUNTRY_CAPS={'HR':900,'LT':900}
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
