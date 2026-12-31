#!/usr/bin/env python3
"""Immutable first Europe batch. No user-supplied path, URL, or country outside allowlist."""
import argparse,json,re
DATE='2026-12-29'
PINS={"LU":["luxembourg",65000000,0.06,0.045,6.1319,49.6116,"bd5243f3cbc11d33fee3eb9182d9c92a","d5f706e4a3d25d9f51736659b96b018883e7fcf8fe7752e84d6c56d8abfb521a"],"ME":["montenegro",45000000,0.1,0.06,19.2594,42.441,"a2c915613f6f44c0aba45e8f215c8a61","5b8871aa68125e4918b9e9676e5f1d7578b88e6c0aa26971c1fbf162fabad92e"],"MK":["macedonia",40000000,0.1,0.06,21.4317,41.9981,"03e7870facc7d89fb6c1a8e8bda8dbba","61883f3033f775e176d8bbbfd2f9874b5c9876b8182c9737c11d6f588964a60f"],"AL":["albania",75000000,0.1,0.06,19.8187,41.3275,"e25e38024bf5ce59cbdfee3f0791994d","2902604dc74bdfcd918a915223ef35541c11f62e54830e3190126be1dade0162"]}
ORDER=tuple(PINS)  # historical batch 1, preserved
# Batch 2: exact official dated MD5, polygon SHA-256 and HEAD byte lengths.
BATCH2_PINS={"EE":["estonia",125701178,0.1,0.06,24.7536,59.437,"8cbe9ab99c302346768be4f7c7109f13","b3b3cd600b60c5321b1fd2090ecd3266f7a9002e5ec3f3ff9281b9759d71d6ca"],"LV":["latvia",142341306,0.1,0.06,24.1052,56.9496,"b9e0d640ee507dbe51f4859466cb8db7","bb72540002e4818f7562512bda0e7629d5c7668205e0d005fe1685baf175b712"],"BA":["bosnia-herzegovina",163752659,0.1,0.06,18.4131,43.8563,"88f8132139318a5c18141c7e54d47dd1","c3e69fbb289a3211d0d981d3b6f25a2422520a4b0d6ed7d22913f222c10168be"],"HR":["croatia",203335161,0.1,0.06,15.9819,45.815,"a22328e51979d3155dd49cbf21075a9b","ea8602553dd37ebcd37098e6b27923cb6a976a8f604f72efff576e7ad565ee6e"],"LT":["lithuania",225383854,0.1,0.06,25.2797,54.6872,"5f59de62db82df409b6ec1df7210e035","e39eed51feb99a540263bd825787ce14fdb0207a4b62e5439f199b49abd20f26"]}
BATCH2=tuple(BATCH2_PINS)
BATCH2_BYTES={"EE":[125701178,4293],"LV":[142341306,4696],"BA":[163752659,12167],"HR":[203335161,17654],"LT":[225383854,8447]}
PINS.update(BATCH2_PINS)
def require(ok,msg):
    if not ok:raise ValueError(msg)
def validate(pin):
    c=pin['country'];require(c in PINS and pin['date']==DATE,'Unsupported batch country/date')
    slug,cap,dx,dy,lon,lat,md5,poly=PINS[c]
    require(pin['sourceURL']==f'https://download.geofabrik.de/europe/{slug}/{slug}-261229.osm.pbf' and pin['polyURL']==f'https://download.geofabrik.de/europe/{slug}/{slug}.poly','Source URL mismatch')
    require(pin['officialMD5']==md5 and pin['polySHA256']==poly and 0<pin['bytes']<=cap and 0<pin['polyBytes']<=256*1024,'Source pin mismatch')
    if c in BATCH2_BYTES:require([pin['bytes'],pin['polyBytes']]==BATCH2_BYTES[c],'Exact batch 2 source length mismatch')
    require(re.fullmatch(r'[a-f0-9]{64}',pin['sourceSHA256']) and re.fullmatch(r'2026-12-29T\d{2}:\d{2}:\d{2}Z',pin['timestamp']),'Source SHA/time invalid')
    return PINS[c]
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('country',choices=PINS);a=p.parse_args()
    slug,cap,dx,dy,*_=PINS[a.country];print(slug,cap,dx,dy)


