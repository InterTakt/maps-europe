#!/usr/bin/env python3
"""Pilot source pin from dated official Geofabrik files; never use latest."""
import argparse,hashlib,json,re
from pathlib import Path
PILOTS={'LI':('liechtenstein',8_000_000),'SI':('slovenia',400_000_000)}
OFFICIAL={'LI':('fabafff9581aace85f5bb23b828ab0cb','0e3b94b2bf27d91dbcc412760d0c81c3ce047a42c5df4470d94f79c8b0ce7c3c'),'SI':('0ada50e0f0a4ea5906bee953970a13b4','f5813a8cda35bb54b0d3123e62701165e10068f532b0aa0fda70926f2d7ddc32')}
def require(c,msg):
    if not c:raise ValueError(msg)
def check_pin(country,checksum_text,pbf,poly,stamp):
    slug,cap=PILOTS[country];name=slug+'-261229.osm.pbf'
    m=re.fullmatch(r'([a-f0-9]{32}) [ *]'+re.escape(name)+r'\s*',checksum_text)
    require(m is not None,'Official MD5 file does not describe exact dated PBF')
    require(0<pbf.stat().st_size<=cap and 0<poly.stat().st_size<=256*1024,'Source size limit')
    with pbf.open('rb') as f:actual=hashlib.file_digest(f,'md5').hexdigest()
    require(actual==m[1],'Official MD5 mismatch')
    require(bool(re.fullmatch(r'2026-12-29T\d{2}:\d{2}:\d{2}Z',stamp or '')),'Wrong PBF replication timestamp')
    def sha(p):
        with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
    base='https://download.geofabrik.de/europe/'+slug+'/'
    return {'country':country,'date':'2026-12-29','sourceURL':base+name,'polyURL':base+slug+'.poly','officialMD5':actual,'sourceSHA256':sha(pbf),'polySHA256':sha(poly),'timestamp':stamp,'bytes':pbf.stat().st_size,'polyBytes':poly.stat().st_size}
def main():
    import osmium
    p=argparse.ArgumentParser();p.add_argument('country',choices=PILOTS);p.add_argument('pbf',type=Path);p.add_argument('poly',type=Path);p.add_argument('md5',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    require(a.md5.stat().st_size<=256,'Checksum file too large')
    reader=osmium.io.Reader(str(a.pbf));stamp=reader.header().get('osmosis_replication_timestamp');reader.close()
    pin=check_pin(a.country,a.md5.read_text(),a.pbf,a.poly,stamp)
    require((pin['officialMD5'],pin['polySHA256'])==OFFICIAL[a.country],'Official pinned metadata changed')
    with a.output.open('x') as out:json.dump(pin,out,indent=2)
    print(json.dumps(pin),flush=True)
if __name__=='__main__':main()

