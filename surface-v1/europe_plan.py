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
# Batch 3 exact official dated source metadata; no latest fallback.
BATCH3_PINS={"MT":["malta",9090952,0.1,0.06,14.5146,35.8989,"a8fa2fde8156eff6f2499f05800cf043","8f8435941862120b21516313cd5e50492e755970902182c544db5772e8f60998"],"IS":["iceland",65089020,0.2,0.12,-21.9426,64.1466,"db0152e91521ecce6176a59d5574ef2f","2c19f514be888d1b89802a20fbe43157188183dc9a0b49277ee891e68962bb79"],"MD":["moldova",101854593,0.1,0.06,28.8353,47.0105,"5fee4eaad4c5f6224da8235576c8d838","07aa3c2c5a1aa1b7515d51a6052088ad4fe848d65d232793528c99fdc8c74664"],"BG":["bulgaria",181317905,0.1,0.06,23.3219,42.6977,"b21b0cb7a759c413ea778c8ee4362d29","3b57c5073e24878406a2572135f845c1f89ac4c5a82d84ee01bdbfd467a4ea90"],"SK":["slovakia",350983751,0.1,0.06,17.1077,48.1486,"59c89b0034ee41f589e2e400b3f88a58","527054d374076434ac0dba8da500bd06ebb34b740e7fafcf59e5fc5993b3a7c7"]}
BATCH3=tuple(BATCH3_PINS)
BATCH3_BYTES={"MT":[9090952,263],"IS":[65089020,207],"MD":[101854593,9563],"BG":[181317905,8633],"SK":[350983751,11578]}
PINS.update(BATCH3_PINS)
# Single exact next-stage pin, independently downloaded 31 Dec 2026.
# Pristina city witness GeoNames 786714 (not district).
BATCH4_PINS={'XK':['kosovo',30975226,0.1,0.06,21.16688,42.67272,'8a86ac658fb81ad6876be611a7c5e544','b4c60ac384cb1c4fd9925feeb88718a5c95aa0b9c1cd25138cfb0c7f4a034170']}
BATCH4_BYTES={'XK':[30975226,4727]}
PINS.update(BATCH4_PINS)
def require(ok,msg):
    if not ok:raise ValueError(msg)
def validate(pin):
    c=pin['country'];require(c in PINS and pin['date']==DATE,'Unsupported batch country/date')
    slug,cap,dx,dy,lon,lat,md5,poly=PINS[c]
    require(pin['sourceURL']==f'https://download.geofabrik.de/europe/{slug}/{slug}-261229.osm.pbf' and pin['polyURL']==f'https://download.geofabrik.de/europe/{slug}/{slug}.poly','Source URL mismatch')
    require(pin['officialMD5']==md5 and pin['polySHA256']==poly and 0<pin['bytes']<=cap and 0<pin['polyBytes']<=256*1024,'Source pin mismatch')
    exact={**BATCH2_BYTES,**BATCH3_BYTES,**BATCH4_BYTES}
    if c in exact:require([pin['bytes'],pin['polyBytes']]==exact[c],'Exact pinned source length mismatch')
    require(re.fullmatch(r'[a-f0-9]{64}',pin['sourceSHA256']) and re.fullmatch(r'2026-12-29T\d{2}:\d{2}:\d{2}Z',pin['timestamp']),'Source SHA/time invalid')
    if c=='XK':require(pin['sourceSHA256']=='2ff32293f2216c90cf88cb0deddbe2315ef086457a9626e988f19bf68bf43857' and pin['timestamp']=='2026-12-29T21:22:51Z','Exact Kosovo source SHA/time mismatch')
    return PINS[c]
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('country',choices=PINS);a=p.parse_args()
    slug,cap,dx,dy,*_=PINS[a.country];print(slug,cap,dx,dy)



