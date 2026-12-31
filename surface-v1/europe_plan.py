#!/usr/bin/env python3
"""Immutable first Europe batch. No user-supplied path, URL, or country outside allowlist."""
import argparse,json,re
DATE='2026-12-29'
PINS={"LU":["luxembourg",65000000,0.06,0.045,6.1319,49.6116,"bd5243f3cbc11d33fee3eb9182d9c92a","d5f706e4a3d25d9f51736659b96b018883e7fcf8fe7752e84d6c56d8abfb521a"],"ME":["montenegro",45000000,0.1,0.06,19.2594,42.441,"a2c915613f6f44c0aba45e8f215c8a61","5b8871aa68125e4918b9e9676e5f1d7578b88e6c0aa26971c1fbf162fabad92e"],"MK":["macedonia",40000000,0.1,0.06,21.4317,41.9981,"03e7870facc7d89fb6c1a8e8bda8dbba","61883f3033f775e176d8bbbfd2f9874b5c9876b8182c9737c11d6f588964a60f"],"AL":["albania",75000000,0.1,0.06,19.8187,41.3275,"e25e38024bf5ce59cbdfee3f0791994d","2902604dc74bdfcd918a915223ef35541c11f62e54830e3190126be1dade0162"]}
ORDER=tuple(PINS)
def require(ok,msg):
    if not ok:raise ValueError(msg)
def validate(pin):
    c=pin['country'];require(c in PINS and pin['date']==DATE,'Unsupported batch country/date')
    slug,cap,dx,dy,lon,lat,md5,poly=PINS[c]
    require(pin['sourceURL']==f'https://download.geofabrik.de/europe/{slug}/{slug}-261229.osm.pbf' and pin['polyURL']==f'https://download.geofabrik.de/europe/{slug}/{slug}.poly','Source URL mismatch')
    require(pin['officialMD5']==md5 and pin['polySHA256']==poly and 0<pin['bytes']<=cap and 0<pin['polyBytes']<=256*1024,'Source pin mismatch')
    require(re.fullmatch(r'[a-f0-9]{64}',pin['sourceSHA256']) and re.fullmatch(r'2026-12-29T\d{2}:\d{2}:\d{2}Z',pin['timestamp']),'Source SHA/time invalid')
    return PINS[c]
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('country',choices=PINS);a=p.parse_args()
    slug,cap,dx,dy,*_=PINS[a.country];print(slug,cap,dx,dy)

