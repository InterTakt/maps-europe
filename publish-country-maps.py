#!/usr/bin/env python3
"""Idempotent, repository-scoped GitHub release publisher. Defaults to dry run.

No public index until the separate central-index updater verifies the returned
country index and release assets. No overwrite, delete, force or external secret.
"""
import argparse, base64, hashlib, json, os, re, subprocess, time
from urllib.parse import urlencode
from collections import defaultdict
from pathlib import Path
REPO='InterTakt/maps-europe'
ASSET_MAX=96*1024**2
TAG=re.compile(r'karten-\d{4}-\d{2}-\d{2}-at(?:-merged)?-\d{2}')
FILE=re.compile(r'at-\d{8}-x\d{4}-y\d{4}(?:-[1-4]x[1-4])?\.osm\.json\.gz')
LICENSE='© OpenStreetMap-Mitwirkende, https://www.openstreetmap.org/copyright\nODbL 1.0: https://opendatacommons.org/licenses/odbl/1-0/\nQuelle https://download.geofabrik.de/europe/austria-261229.osm.pbf\nNur als vollständige Rechtecke belegte Quellenzellen angeboten; Grenzabdeckung noch nicht vollständig.\n'

def require(cond,msg):
    if not cond: raise ValueError(msg)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
class RemoteError(RuntimeError):
    def __init__(self,message,status=None,transient=False):
        super().__init__(message);self.status=status;self.transient=transient
def gh(*args,allow_missing=False):
    p=subprocess.run(['gh',*args],check=False,capture_output=True,text=True)
    if p.returncode:
        match=re.search(r'HTTP (\d{3})',p.stderr);status=int(match.group(1)) if match else None
        if allow_missing and (status==404 or 'release not found' in p.stderr.lower()):return None
        raise RemoteError(f'gh {args[0]} fehlgeschlagen: {p.stderr.strip()}',status,status in (500,502,503,504))
    return p.stdout
def pages(raw):
    # gh --paginate emits adjacent JSON arrays. Unlike --slurp this also
    # works on older GitHub CLI installations.
    d=json.JSONDecoder();out=[];pos=0
    while pos<len(raw):
        while pos<len(raw) and raw[pos].isspace():pos+=1
        if pos==len(raw):break
        row,pos=d.raw_decode(raw,pos);require(isinstance(row,list),'Unerwartete API-Seitenstruktur');out.append(row)
    require(bool(out),'Leere API-Paginierung');return out
def api(path,method='GET',fields=(),paginate=False,allow_missing=False):
    for attempt in range(3 if method=='GET' else 1):
        try:
            p=gh('api',path,'--method',method,*(['--paginate'] if paginate else []),*sum((['-f' if x.startswith('make_latest=') else '-F',x] for x in fields),[]),allow_missing=allow_missing)
            if p is None:return None
            return pages(p) if paginate else json.loads(p)
        except RemoteError as e:
            if method!='GET' or not e.transient or attempt==2:raise
            time.sleep(2**(attempt+1))
def lookup(repo,tag):
    # REST /releases/tags/{tag} is documented as published releases only.
    # Authenticated list with Contents write sees drafts too.
    releases=[r for page in api(f'repos/{repo}/releases?per_page=100',paginate=True) for r in page if r.get('tag_name')==tag]
    require(len(releases)<=1,f'Mehrere Releases/Drafts für {tag}; keine automatische Änderung')
    return releases[0] if releases else None
def public_lookup(repo,tag):
    return api(f'repos/{repo}/releases/tags/{tag}',allow_missing=True)
def remote_assets(repo,rid):
    require(type(rid) is int and rid>0,'Ungültige Release-ID')
    return [a for page in api(f'repos/{repo}/releases/{rid}/assets?per_page=100',paginate=True) for a in page]
def check_remote(asset,entry):
    require(asset['state']=='uploaded' and asset['size']==entry['bytes'] and asset.get('digest')=='sha256:'+entry['sha256'], f"Remotegröße/Digest weichen ab oder fehlen: {entry['file']}")
def expected_from_file(path):return {'file':path.name,'bytes':path.stat().st_size,'sha256':sha(path)}
def asset_map(repo,rid,wanted):
    existing=remote_assets(repo,rid);by_name={a['name']:a for a in existing}
    require(len(by_name)==len(existing),'Doppelte Remote-Namen')
    require(not(set(by_name)-set(wanted)),'Unerwartete Remote-Assets')
    for name,e in by_name.items():check_remote(e,wanted[name])
    return by_name
def upload_by_id(repo,rid,path):
    # Direct, documented upload endpoint, never a draft tag lookup.
    # Keep credential out of argument list/logs; fixed HTTPS origin, no redirects.
    require(repo==REPO and type(rid) is int and rid>0,'Unzulässiges Uploadziel')
    token=os.environ.get('GH_TOKEN','');require(bool(token) and all(c.isalnum() or c in '_-' for c in token),'Ungültiger Workflow-Token')
    path=Path(path).resolve();name=path.name;require(path.is_file() and re.fullmatch(r'[A-Za-z0-9._-]+',name),'Ungültiger Asset-Name')
    url=f'https://uploads.github.com/repos/{repo}/releases/{rid}/assets?'+urlencode({'name':name})
    cfg='header = "Authorization: Bearer '+token+'"\n'
    p=subprocess.run(['curl','-q','--proto','=https','--max-redirs','0','--silent','--show-error','--fail-with-body','--connect-timeout','30','--max-time','240','--request','POST','--header','Content-Type: application/octet-stream','--data-binary','@'+str(path),'--write-out','\n%{http_code}','--config','-',url],input=cfg,capture_output=True,text=True,check=False)
    body,_,status=p.stdout.rpartition('\n');code=int(status) if status.isdigit() else 0
    if p.returncode or code!=201:
        # Retry only temporary network/5xx errors and only after checking
        # whether the exact asset already arrived. Rate limits stop safely.
        temporary=code in (500,502,503,504) or code==0 and p.returncode in (5,6,7,18,28,52,55,56)
        raise RemoteError(f'Asset-Upload {name} fehlgeschlagen (HTTP {code}, curl {p.returncode})',code,temporary)
    return json.loads(body)
def upload(repo,tag,rid,wanted,path_by_name):
    by_name=asset_map(repo,rid,wanted);missing=sorted(set(wanted)-set(by_name))
    # No clobber/deletion. A GitHub "starter" asset is a blocker, never
    # silently replaced. Resume only from matching remote assets.
    for i,name in enumerate(missing,1):
        for attempt in range(3):
            try:
                received=upload_by_id(repo,rid,path_by_name[name])
                require(received.get('name')==name and received.get('state')=='uploaded' and received.get('size')==wanted[name]['bytes'],'Uploadantwort weicht ab')
                if received.get('digest') is not None:check_remote(received,wanted[name])
                else:
                    # GitHub can take a moment to expose the server digest.
                    # Never accept a missing digest as success.
                    found=None
                    for wait in range(5):
                        matches=[a for a in remote_assets(repo,rid) if a.get('name')==name]
                        require(len(matches)<=1,'Doppelte Remote-Namen')
                        if matches and matches[0].get('digest') is not None:found=matches[0];break
                        time.sleep(2**wait)
                    require(found is not None,'Remote-Digest noch nicht verfügbar; Staging kann später erneut publiziert werden')
                    check_remote(found,wanted[name])
                break
            except RemoteError as e:
                present=asset_map(repo,rid,wanted)
                if name in present:break
                if not e.transient or attempt==2:raise
                time.sleep(2**(attempt+2))
        print('UPLOAD VERIFIED',tag,i,'/',len(missing),name,flush=True)
        time.sleep(8)
    after=asset_map(repo,rid,wanted);require(set(after)==set(wanted),f'Unvollständige Remote-Assets {tag}')
    print('REMOTE VERIFIED',tag,len(after),flush=True)

def stage(root):
    root=root.resolve();m=json.loads((root/'manifest-v1-staging.json').read_text());s=json.loads((root/'summary.json').read_text());a=json.loads((root/'audit.json').read_text())
    require(m['veroeffentlicht'] is False and s['prepared'] is True and s['country']=='AT','Staging nicht vollständig')
    if s.get('grouped'):
        require(s['worst3x3SourceMosaicRawBytes']<=512*1024**2,'Dekomprimierte Startmosaike überschreiten die Clientgrenze; kleinere Gruppen erforderlich')
        require(a['audited']==s['count'] and a['exactPartition'] and a['exactOSMUnion'] and a['geometryCoverageVerified'] and a['mergedManifestSHA256']==sha(root/'manifest-v1-staging.json') and a['sourceAuditSHA256']==s['sourceAuditSHA256'],'Gruppenaudit unvollständig')
    else:require(a['audited']==s['tileCount'],'Quellaudit unvollständig')
    require(s['source']['parent_sha256']=='ad5c64629e706d3a385ca2d30d9ed6f042fe2fdafbb2e13357ea297581b7c75f','Falscher AT-Quellhash')
    require(s['sizeBlocked']==0,'Zu große vollständige Zellen')
    entries=m['pakete'];require(len(entries)==s['count'] and len(entries)>0,'Kataloganzahl nicht plausibel')
    groups=defaultdict(list);names=set()
    for e in entries:
        require(FILE.fullmatch(e['file']) and TAG.fullmatch(e['releaseTag']) and e['coverage']=='full' and e['country']=='AT','Ungültiger Eintrag')
        require(e['file'] not in names and 0<e['bytes']<=ASSET_MAX and e['rawBytes']<=512*1024**2,'Doppelte/überdimensionierte Datei')
        names.add(e['file']);path=root/'assets'/e['file'];require(path.is_file() and e['bytes']==path.stat().st_size and sha(path)==e['sha256'],'Lokaler Hash oder Dateigröße stimmt nicht')
        require(e['snapshot']=={'parent_sha256':s['source']['parent_sha256'],'zeitstand':s['source']['zeitstand']},'Snapshotabweichung')
        groups[e['releaseTag']].append(e)
    require(sum(e['bytes'] for e in entries)==s['completeRectanglesBytes'],'Oberes Größenlimit oder Summe inkonsistent')
    for tag,group in groups.items():require(len(group)<=900,'Maximal 900 Kartenassets/Release')
    return s,m,groups

def draft(repo,tag,wanted):
    require(repo==REPO,'Unzulässiges Release-Repository')
    r=lookup(repo,tag)
    if not r:
        # Create returns the actual database ID. Do not locate the draft
        # through the published-only tag endpoint.
        r=api(f'repos/{repo}/releases',method='POST',fields=('tag_name='+tag,'draft=true','target_commitish=main','name=InterTakt Karten '+tag,'body='+LICENSE))
        require(r and r.get('draft') is True and r.get('tag_name')==tag and type(r.get('id')) is int and r['id']>0,'Draft-Erstellung nicht bestätigt')
        print('DRAFT CREATED',tag,'ID',r['id'],flush=True)
    else:
        require(r.get('tag_name')==tag and type(r.get('id')) is int and r['id']>0 and type(r.get('draft')) is bool,'Release-Identität unklar')
        print('DRAFT/RELEASE FOUND',tag,'ID',r['id'],'draft',r['draft'],flush=True)
    if not r['draft']:
        current=asset_map(repo,r['id'],wanted);require(set(current)==set(wanted),'Vorhandenes öffentliches Release weicht ab')
    return r
def promote(repo,tag,r,wanted):
    require(repo==REPO and type(r.get('id')) is int and r['id']>0,'Unzulässige Release-ID')
    # Re-check all assets by actual database ID immediately before publish.
    before=asset_map(repo,r['id'],wanted);require(set(before)==set(wanted),'Draft enthält nicht alle geprüften Assets')
    if r['draft']:
        changed=api(f'repos/{repo}/releases/{r["id"]}',method='PATCH',fields=('draft=false','make_latest=false','target_commitish=main'))
        require(changed and changed.get('id')==r['id'] and changed.get('tag_name')==tag and changed.get('draft') is False,'Veröffentlichungsantwort unklar')
    # The published-only tag endpoint is appropriate only now. Allow bounded
    # propagation time, but never create a second release or repeat PATCH.
    after=None
    for attempt in range(5):
        after=public_lookup(repo,tag)
        if after is not None:break
        time.sleep(2**attempt)
    require(after and after.get('id')==r['id'] and after.get('tag_name')==tag and after.get('draft') is False,'Veröffentlichung nicht bestätigt')
    current=asset_map(repo,after['id'],wanted);require(set(current)==set(wanted),'Öffentliche Assets weichen ab')
    print('PUBLISHED VERIFIED',tag,len(current),flush=True)

def commit_manifest(repo,manifest):
    # Only this single country manifest in the same authorized repository.
    # An existing different manifest requires a separately approved update.
    path='laender/AT/manifest-v1.json';endpoint=f'repos/{repo}/contents/{path}'
    raw=manifest.read_bytes();existing=api(endpoint+'?ref=main',allow_missing=True)
    if existing is None:
        payload={'message':'AT Kartenkatalog 2026-12-29 – verifizierte Teilabdeckung','content':base64.b64encode(raw).decode('ascii'),'branch':'main'}
        p=subprocess.run(['gh','api',endpoint,'--method','PUT','--input','-'],input=json.dumps(payload),capture_output=True,text=True)
        if p.returncode:raise RuntimeError('Länderkatalog-Commit fehlgeschlagen: '+p.stderr.strip())
        ref=json.loads(p.stdout)['commit']['sha']
    else:
        require(base64.b64decode(existing['content'])==raw,'Vorhandener Länderkatalog unterscheidet sich; keine unerlaubte Aktualisierung')
        ref=api(f'repos/{repo}/git/ref/heads/main')['object']['sha']
    require(re.fullmatch(r'[a-f0-9]{40}',ref),'Commit SHA fehlt')
    pinned=api(endpoint+'?ref='+ref)
    require(pinned['type']=='file' and base64.b64decode(pinned['content'])==raw,'Commit-gebundene Datei nicht unabhängig verifiziert')
    return path,ref

def main(root,publish):
    s,m,groups=stage(root)
    print('LOCAL VERIFIED',s['count'],'full cells',s['completeRectanglesBytes'],'bytes; excluded',s['unavailableCount'],'partial',flush=True)
    if not publish:return
    require(os.getenv('GITHUB_ACTIONS')=='true' and os.getenv('GITHUB_REPOSITORY','').lower()==REPO.lower() and os.getenv('GITHUB_EVENT_NAME')=='workflow_dispatch' and os.getenv('GH_TOKEN'),'Nur manuell gestarteter Repository-Workflow mit GITHUB_TOKEN erlaubt')
    # A signed-off rebuild may expose only independently audited full source rectangles.
    # No public release until all shards have matching assets.
    staging=root/'publisher';staging.mkdir(exist_ok=True)
    licence=staging/'QUELLEN-ODbL.txt';licence.write_text(LICENSE,encoding='utf8')
    rels={}
    for tag,es in sorted(groups.items()):
        paths={e['file']:root/'assets'/e['file'] for e in es};paths[licence.name]=licence
        wanted={e['file']:e for e in es};wanted[licence.name]=expected_from_file(licence)
        r=draft(REPO,tag,wanted)
        if r['draft']:upload(REPO,tag,r['id'],wanted,paths)
        rels[tag]=(r,wanted)
    for tag,(r,wanted) in rels.items():promote(REPO,tag,r,wanted)
    # Country manifest only becomes available when every referenced shard is verified public.
    entries=[{**{k:v for k,v in e.items() if k not in ('inputs','inputRawBytes','inputBytes','inputRecords','duplicateRecordsRemoved')},'land':'AT','kontinent':'EU','repository':REPO} for e in m['pakete']]
    final={**m,'veroeffentlicht':True,'land':'AT','kontinent':'EU','downloadBytes':s['completeRectanglesBytes'],'cacheBytes':s['completeRectanglesBytes'],'unavailableCount':s['unavailableCount'],'pakete':entries}
    manifest=staging/'manifest-v1-at.json'
    manifest.write_text(json.dumps(final,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf8')
    path,ref=commit_manifest(REPO,manifest)
    # No cross-repo write: root approves and independently verifies the world index.
    bb=[min(e['bbox'][0] for e in entries),min(e['bbox'][1] for e in entries),max(e['bbox'][2] for e in entries),max(e['bbox'][3] for e in entries)]
    pointer={'land':'AT','kontinent':'EU','repo':'maps-europe','ref':ref,'path':path,'sha256':sha(manifest),'bytes':manifest.stat().st_size,'datenBytes':s['completeRectanglesBytes'],'anzahl':len(entries),'bbox':bb,'abdeckung':'teilweise' if s['unavailableCount'] else 'vollstaendig'}
    line='INDEX POINTER '+json.dumps(pointer,ensure_ascii=False)
    print(line,flush=True)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf-8') as f:f.write('\n```json\n'+json.dumps(pointer,ensure_ascii=False,indent=2)+'\n```\n')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--publish',action='store_true');a=p.parse_args();main(a.root,a.publish)
