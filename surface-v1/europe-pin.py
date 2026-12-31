#!/usr/bin/env python3
"""Pilot source pin from dated official Geofabrik files; never use latest."""
import argparse,hashlib,json,re
from pathlib import Path
from europe_plan import PINS,validate
PILOTS={k:(v[0],v[1]) for k,v in PINS.items()}
OFFICIAL={k:(v[6],v[7]) for k,v in PINS.items()}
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
    validate(pin)
    with a.output.open('x') as out:json.dump(pin,out,indent=2)
    print(json.dumps(pin),flush=True)
if __name__=='__main__':main()

