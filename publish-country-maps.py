#!/usr/bin/env python3
"""Idempotent, repository-scoped GitHub release publisher. Defaults to dry run.

No public index until the separate central-index updater verifies the returned
country index and release assets. No overwrite, delete, force or external secret.
"""
import argparse, base64, hashlib, json, os, re, subprocess, time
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
def gh(*args,allow_missing=False):
    p=subprocess.run(['gh',*args],check=False,capture_output=True,text=True)
    if p.returncode:
        if allow_missing and ('HTTP 404' in p.stderr or 'release not found' in p.stderr.lower()):return None
        raise RuntimeError(f'gh {args[0]} fehlgeschlagen: {p.stderr.strip()}')
    return p.stdout
def api(path,method='GET',fields=(),paginate=False,allow_missing=False):
    p=gh('api',path,'--method',method,*(['--paginate','--slurp'] if paginate else []),*sum((['-f' if x.startswith('make_latest=') else '-F',x] for x in fields),[]),allow_missing=allow_missing)
    return json.loads(p) if p is not None else None
def lookup(repo,tag):return api(f'repos/{repo}/releases/tags/{tag}',allow_missing=True)
def remote_assets(repo,rid):
    return [a for page in api(f'repos/{repo}/releases/{rid}/assets?per_page=100',paginate=True) for a in page]
def check_remote(asset,entry):
    require(asset['state']=='uploaded' and asset['size']==entry['bytes'] and asset.get('digest')=='sha256:'+entry['sha256'], f"Remotegröße/Digest weichen ab oder fehlen: {entry['file']}")
def expected_from_file(path):return {'file':path.name,'bytes':path.stat().st_size,'sha256':sha(path)}
def upload(repo,tag,rid,wanted,path_by_name):
    existing=remote_assets(repo,rid)
    by_name={a['name']:a for a in existing}
    require(len(by_name)==len(existing),'Doppelte Remote-Namen')
    require(not(set(by_name)-set(wanted)),f'Unerwartete Assets in {tag}')
    for name,e in by_name.items():check_remote(e,wanted[name])
    missing=sorted(set(wanted)-set(by_name))
    # Do not clobber uploaded assets; retries resume from a clean draft.
    # GitHub generally limits write requests to 500/h, with lower dynamic
    # limits possible. Sequential 8-second pacing (<=450/h) leaves headroom.
    # Rate-limit errors stop the job; no retry storm or account sharding.
    for name in missing:
        gh('release','upload',tag,str(path_by_name[name]),'--repo',repo)
        time.sleep(8)
    after=remote_assets(repo,rid)
    require(len(after)==len(wanted) and {a['name'] for a in after}==set(wanted),f'Unvollständige Remote-Assets {tag}')
    for a in after:check_remote(a,wanted[a['name']])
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
    r=lookup(repo,tag)
    if not r:
        gh('release','create',tag,'--repo',repo,'--draft','--title',f'InterTakt Karten {tag}','--notes',LICENSE)
        r=lookup(repo,tag)
    require(r is not None,'Release nicht gefunden')
    if not r['draft']:
        current=remote_assets(repo,r['id']);require(len(current)==len(wanted) and {a['name'] for a in current}==set(wanted),'Vorhandenes öffentliches Release weicht ab')
        for a in current:check_remote(a,wanted[a['name']])
    return r
def promote(repo,tag,r,wanted):
    if r['draft']:
        api(f'repos/{repo}/releases/{r["id"]}',method='PATCH',fields=('draft=false','make_latest=false'))
    after=lookup(repo,tag);require(after and not after['draft'],'Veröffentlichung nicht bestätigt')
    current=remote_assets(repo,after['id']);require(len(current)==len(wanted) and {a['name'] for a in current}==set(wanted),'Öffentliche Assets weichen ab')
    for a in current:check_remote(a,wanted[a['name']])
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
