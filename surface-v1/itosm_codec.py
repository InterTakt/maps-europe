"""InterTakt raw OSM codec v2: deterministic lossless gzip/binary transport.

No external dependencies. Same OSM record values/order and source metadata as
legacy JSON; no lossy simplification. Bounded actual inflation and *logical*
canonical JSON size, including repeated dictionary strings. No untrusted code.
ITOSM1 was an unpublished prototype and is intentionally not accepted here.
"""
from __future__ import annotations
import gzip, hashlib, json, math, os, re, tempfile
from pathlib import Path
MAGIC=b'ITOSM2\x00'
SCALE=10_000_000
TYPES=('node','way','relation')
TID={x:i for i,x in enumerate(TYPES)}
MAX_LOGICAL=512*1024**2
MAX_PACKED=512*1024**2
MAX_REMOTE=96*1024**2
MAX_META=64*1024
MAX_STRINGS=2_000_000
MAX_STRING_BYTES=1024*1024
MAX_TABLE_BYTES=128*1024**2
MAX_RECORD=16*1024**2
MAX_ELEMENTS=8_000_000
MAX_PARTS=65535
MAX_ID=2**53-1
MAX_VARINT=2**64-1

def require(c,msg):
    if not c:raise ValueError(msg)
def strict_json(data):
    def unique(pairs):
        d={}
        for k,v in pairs:
            require(k not in d,'Doppelter JSON-Schlüssel');d[k]=v
        return d
    return json.loads(data,object_pairs_hook=unique,parse_constant=lambda v:(_ for _ in ()).throw(ValueError('Ungültige JSON-Zahl')))
def compact(v):
    return json.dumps(v,ensure_ascii=False,separators=(',',':'),sort_keys=True,allow_nan=False).encode('utf-8')
def uv(b,n):
    require(type(n) is int and 0<=n<=MAX_VARINT,'Ungültige Ganzzahl')
    while n>=128:b.append((n&127)|128);n>>=7
    b.append(n)
def sv(b,n):uv(b,2*n if n>=0 else -2*n-1)
def block(b,data):uv(b,len(data));b.extend(data)
def ident(v):
    require(type(v) is int and 0<v<=MAX_ID,'Ungültige OSM-ID')
    return v
def coord(v,limit):
    require(type(v) in (float,int) and math.isfinite(v) and -limit<=v<=limit,'Ungültige OSM-Koordinate')
    x=round(v*SCALE)
    require(x/SCALE==v,'OSM-Koordinaten genauer als 1e-7°; Legacy-Format verwenden')
    return x
def ndim(x):return type(x) in (int,float) and math.isfinite(x)
def validate_metadata(m):
    require(isinstance(m,dict) and set(m)=={'bounds','quelle'},'Unbekannte OSM-Metadaten')
    box=m['bounds'];q=m['quelle']
    require(isinstance(box,list) and len(box)==4 and all(ndim(v) for v in box) and -180<=box[0]<box[2]<=180 and -85<box[1]<box[3]<85,'Ungültige Kartengrenzen')
    require(isinstance(q,dict) and all(isinstance(k,str) and isinstance(v,str) for k,v in q.items()),'Unbekannte Quellenmetadaten')
    require(q.get('art')=='pbf-ausschnitt' and q.get('lizenz')=='ODbL 1.0' and q.get('attribution','').startswith('© OpenStreetMap-Mitwirkende'),'Nicht freigegebene OSM-Quelle/Lizenz')
    require(re.fullmatch(r'[0-9a-f]{64}',q.get('parent_sha256','')) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z',q.get('zeitstand','')),'Ungültiger OSM-Quellstand')
    require('edition' not in q or q['edition']=='surface-mp-v1','Ungültige Kartenedition')
    require(not any(k in q for k in ('user','uid','changeset','username')),'OSM-Nutzermetadaten unzulässig')
    return m
def data_head(m):
    # This deterministic order is only an internal raw-size/hash witness.
    return b'{"bounds":'+compact(m['bounds'])+b',"quelle":'+compact(m['quelle'])+b',"elements":['
class Reader:
    def __init__(self,data):self.d=data;self.p=0
    def take(self,n):
        require(type(n) is int and n>=0 and n<=len(self.d)-self.p,'Unvollständiges ITOSM2-Paket')
        p=self.p;self.p+=n;return self.d[p:self.p]
    def byte(self):
        require(self.p<len(self.d),'Unvollständiges ITOSM2-Paket')
        x=self.d[self.p];self.p+=1;return x
    def uv(self,limit=MAX_VARINT):
        v=0
        for i in range(10):
            c=self.byte();v|=(c&127)<<(7*i)
            if c<128:
                require((i==0 or c!=0) and v<=limit,'Ungültige ITOSM2-Varint')
                return v
        raise ValueError('Zu lange ITOSM2-Varint')
    def sv(self):
        v=self.uv();return -(v//2)-1 if v&1 else v//2
    def block(self,limit):return self.take(self.uv(limit))
def declared_size(data,max_logical=MAX_LOGICAL):
    require(data.startswith(MAGIC),'Unbekannte ITOSM-Version')
    r=Reader(data);r.p=len(MAGIC);return r.uv(max_logical)
def read_payload(path,max_unpacked=MAX_PACKED,max_file=MAX_PACKED):
    """Bound the *actual* decompression, including concatenated gzip members."""
    path=Path(path);require(path.is_file() and path.stat().st_size<=max_file,'Kartendatei zu groß oder nicht lesbar')
    with path.open('rb') as f:header=f.read(2)
    if header!=b'\x1f\x8b':
        with path.open('rb') as f:
            data=f.read(max_unpacked+1);require(len(data)<=max_unpacked,'Kartendaten überschreiten die Sicherheitsgrenze');return data
    b=bytearray()
    with gzip.open(path,'rb') as f:
        while True:
            x=f.read(min(1024*1024,max_unpacked-len(b)+1))
            if not x:break
            require(len(b)+len(x)<=max_unpacked,'Entpackte Kartendaten überschreiten die Sicherheitsgrenze')
            b.extend(x)
    return bytes(b)
def encode(d,max_logical=MAX_LOGICAL):
    require(isinstance(d,dict) and set(d)=={'bounds','quelle','elements'},'Unerwartete OSM-Felder, Legacy-Format verwenden')
    m=validate_metadata({k:v for k,v in d.items() if k!='elements'});metadata=compact(m)
    require(len(metadata)<=MAX_META,'Quellenmetadaten zu groß')
    es=d['elements'];require(isinstance(es,list) and len(es)<=MAX_ELEMENTS,'Zu viele OSM-Objekte')
    table={};strings=[];table_bytes=0
    def sid(x):
        nonlocal table_bytes
        require(isinstance(x,str),'OSM-Tags müssen Zeichenketten sein')
        if x not in table:
            s=x.encode('utf8');table_bytes+=len(s)
            require(len(strings)<MAX_STRINGS and len(s)<=MAX_STRING_BYTES and table_bytes<=MAX_TABLE_BYTES,'ITOSM-Wörterbuch zu groß')
            table[x]=len(strings);strings.append(s)
        return table[x]
    head=data_head(m);h=hashlib.sha256(head);logical=len(head)+2;require(logical<=max_logical,'Logische Kartendaten überschreiten die Sicherheitsgrenze');seen=set();nodes=set();needed=set()
    for i,e in enumerate(es):
        require(isinstance(e,dict) and e.get('type') in TID,'Unbekannter OSM-Typ')
        t=TID[e['type']];key=(t,ident(e['id']));require(key not in seen,'Doppelte OSM-ID');seen.add(key)
        allowed={'type','id','tags'}|({'lon','lat'} if t==0 else {'nodes'} if t==1 else {'members'})
        require(set(e)==allowed and isinstance(e['tags'],dict) and len(e['tags'])<=MAX_PARTS,'Unerwartete OSM-Objektfelder')
        for k,v in e['tags'].items():sid(k);sid(v)
        if t==0:coord(e['lon'],180);coord(e['lat'],90);nodes.add(e['id'])
        elif t==1:
            refs=e['nodes'];require(isinstance(refs,list) and len(refs)<=MAX_PARTS,'Ungültige Wegreferenzen')
            for n in refs:needed.add(ident(n))
        else:
            ms=e['members'];require(isinstance(ms,list) and len(ms)<=MAX_PARTS,'Ungültige Relationsmitglieder')
            for x in ms:
                require(isinstance(x,dict) and set(x)=={'type','ref','role'} and x['type'] in TID,'Ungültiges Relationsmitglied')
                ident(x['ref']);sid(x['role'])
        rec=compact(e);require(len(rec)<=MAX_RECORD,'OSM-Einzelobjekt zu groß')
        if i:h.update(b',');logical+=1
        h.update(rec);logical+=len(rec);require(logical<=max_logical,'Logische Kartendaten überschreiten die Sicherheitsgrenze')
    require(needed<=nodes,'Fehlende Wegknoten');del seen,nodes,needed
    h.update(b']}');b=bytearray(MAGIC);uv(b,logical);block(b,metadata);b.extend(h.digest());uv(b,len(strings))
    for s in strings:block(b,s)
    uv(b,len(es));ids=[0,0,0];lon=lat=0
    for e in es:
        t=TID[e['type']];b.append(t);i=e['id'];sv(b,i-ids[t]);ids[t]=i
        tags=e['tags'];uv(b,len(tags))
        for k,v in tags.items():uv(b,table[k]);uv(b,table[v])
        if t==0:
            x,y=coord(e['lon'],180),coord(e['lat'],90)
            # Preserve JSON integer-vs-float and negative zero as well.
            f=(type(e['lon']) is int)|((type(e['lat']) is int)<<1)|((e['lon']==0 and math.copysign(1,e['lon'])<0)<<2)|((e['lat']==0 and math.copysign(1,e['lat'])<0)<<3)
            b.append(f);sv(b,x-lon);sv(b,y-lat);lon,lat=x,y
        elif t==1:
            refs=e['nodes'];uv(b,len(refs));prev=0
            for n in refs:sv(b,n-prev);prev=n
        else:
            ms=e['members'];uv(b,len(ms));prev=[0,0,0]
            for x in ms:
                k=TID[x['type']];b.append(k);sv(b,x['ref']-prev[k]);prev[k]=x['ref'];uv(b,table[x['role']])
        require(len(b)<=MAX_PACKED,'ITOSM2-Paket zu groß')
    require(len(b)<=logical+MAX_META,'ITOSM2-Transportgröße unplausibel')
    return bytes(b)
def decode(data,max_logical=MAX_LOGICAL):
    require(len(data)<=MAX_PACKED,'ITOSM2-Paket zu groß');r=Reader(data);require(r.take(len(MAGIC))==MAGIC,'Unbekannte ITOSM-Version')
    logical=r.uv(max_logical);require(len(data)<=logical+MAX_META,'ITOSM2-Transportgröße unplausibel');m=validate_metadata(strict_json(r.block(MAX_META)));expected=r.take(32)
    head=data_head(m);actual=len(head)+2;require(actual<=logical,'Ungültige logische ITOSM2-Größe')
    h=hashlib.sha256(head);n=r.uv(min(MAX_STRINGS,len(data)-r.p));table=[];qlens=[];strings=set();table_bytes=0
    for _ in range(n):
        raw=r.block(min(MAX_STRING_BYTES,MAX_TABLE_BYTES-table_bytes));table_bytes+=len(raw);s=raw.decode('utf8')
        require(s not in strings,'Doppelte Wörterbuch-Zeichenkette');strings.add(s);table.append(s);qlens.append(len(compact(s)))
    del strings
    count=r.uv(min(MAX_ELEMENTS,logical//30,(len(data)-r.p)//3));es=[];ids=[0,0,0];lon=lat=0;seen=set();nodes=set();needed=set()
    def str_id():return r.uv(len(table)-1)
    for i in range(count):
        t=r.byte();require(t<3,'Unbekannter OSM-Typ');ids[t]=ident(ids[t]+r.sv());key=(t,ids[t]);require(key not in seen,'Doppelte OSM-ID');seen.add(key)
        # Exact record-cost is checked after construction. During construction,
        # enforce safe lower bounds on potentially repeated large strings.
        room=min(MAX_RECORD,logical-actual-(1 if i else 0));require(room>=30,'Logische ITOSM2-Größe überschritten')
        cost=0;tags={}
        def charge(n):
            nonlocal cost
            cost+=n;require(cost<=room,'OSM-Einzelobjekt oder logische Kartengröße überschritten')
        for _ in range(r.uv(min(MAX_PARTS,room//5,(len(data)-r.p)//2))):
            a,c=str_id(),str_id();k=table[a]
            require(k not in tags,'Doppelter OSM-Tag');charge(qlens[a]+qlens[c]+1);tags[k]=table[c]
        e={'type':TYPES[t],'id':ids[t],'tags':tags}
        if t==0:
            flags=r.byte();require(flags<16,'Unbekannte Koordinatenflags')
            lon+=r.sv();lat+=r.sv();require(-180*SCALE<=lon<=180*SCALE and -90*SCALE<=lat<=90*SCALE,'Ungültige OSM-Koordinate')
            def number(x,integer,negative):
                if integer:
                    require(not negative and x%SCALE==0,'Ungültige ganzzahlige Koordinate');return x//SCALE
                if negative:require(x==0,'Ungültiges Vorzeichenflag');return -0.0
                return x/SCALE
            e.update(lon=number(lon,flags&1,flags&4),lat=number(lat,flags&2,flags&8));nodes.add(ids[t])
        elif t==1:
            refs=[];p=0
            for _ in range(r.uv(min(MAX_PARTS,room, len(data)-r.p))):
                p=ident(p+r.sv());charge(len(str(p))+1);refs.append(p);needed.add(p)
            e['nodes']=refs
        else:
            members=[];prev=[0,0,0]
            for _ in range(r.uv(min(MAX_PARTS,room//10,(len(data)-r.p)//3))):
                k=r.byte();require(k<3,'Unbekannter OSM-Mitgliedstyp');prev[k]=ident(prev[k]+r.sv());v=str_id();charge(qlens[v]+len(str(prev[k]))+20)
                members.append({'type':TYPES[k],'ref':prev[k],'role':table[v]})
            e['members']=members
        rec=compact(e);require(len(rec)<=room,'Logische ITOSM2-Größe überschritten')
        if i:h.update(b',');actual+=1
        h.update(rec);actual+=len(rec);es.append(e)
    h.update(b']}');require(r.p==len(data) and actual==logical and h.digest()==expected,'ITOSM2-Prüfsumme, Länge oder Dateiende stimmt nicht')
    require(needed<=nodes,'Fehlende Wegknoten');m['elements']=es;return m
def read_map(path,max_logical=MAX_LOGICAL):
    data=read_payload(path)
    if data.startswith(MAGIC):return decode(data,max_logical)
    require(not data.startswith(b'ITOSM'),'Unbekannte ITOSM-Version')
    require(len(data)<=max_logical,'Logische Kartendaten überschreiten die Sicherheitsgrenze')
    return strict_json(data)
def pack_file(src,dest):
    """Write a new verified file atomically, never overwrite existing maps."""
    src,dest=Path(src),Path(dest);require(not dest.exists(),'Ausgabe existiert bereits')
    d=read_map(src);packed=encode(d);require(decode(packed)==d,'ITOSM2-Roundtrip fehlgeschlagen')
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='itosm-',dir=dest.parent)
    try:
        with os.fdopen(fd,'wb') as f,gzip.GzipFile(filename='',fileobj=f,mode='wb',mtime=0,compresslevel=5) as gz:gz.write(packed)
        p=Path(tmp);require(p.stat().st_size<=MAX_REMOTE,'Kartenpaket überschreitet Downloadgrenze')
        require(read_payload(p)==packed,'Gzip-Rücklesetest fehlgeschlagen')
        # Link is exclusive and atomic; supported by Windows NTFS and Linux.
        os.link(tmp,dest)
    finally:Path(tmp).unlink(missing_ok=True)
    with dest.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
    return {'file':dest.name,'bytes':dest.stat().st_size,'sha256':digest,'encoding':'itosm2','decodedBytes':declared_size(packed),'packedBytes':len(packed),'bbox':d['bounds'],'snapshot':{k:d['quelle'][k] for k in ('parent_sha256','zeitstand','edition') if k in d['quelle']},'elements':len(d['elements'])}

