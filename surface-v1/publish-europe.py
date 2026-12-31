#!/usr/bin/env python3
"""Publish only the separately verified allowlisted Europe v3 water edition, never replace v2/index."""
import argparse,base64,hashlib,importlib.util,json,os,re,subprocess
from pathlib import Path
src=Path(__file__).with_name('verify-europe.py')
spec=importlib.util.spec_from_file_location('v3_verifier',src)
verified=importlib.util.module_from_spec(spec);spec.loader.exec_module(verified)
v1=verified.v1;REPO=v1.REPO;require=v1.require;sha=v1.sha;stage=verified.stage
from europe_plan import validate,PINS

def commit_manifest(repo,manifest,country):
    path='laender/'+country+'/manifest-v3.json';endpoint=f'repos/{repo}/contents/{path}';raw=manifest.read_bytes()
    require(len(raw)<=1024*1024,'Länderkatalog überschreitet Clientgrenze')
    existing=v1.api(endpoint+'?ref=main',allow_missing=True)
    if existing is None:
        payload={'message':country+' Wasseredition surface-mp-v1 2026-12-29 – verifizierte Teilabdeckung','content':base64.b64encode(raw).decode('ascii'),'branch':'main'}
        p=subprocess.run(['gh','api',endpoint,'--method','PUT','--input','-'],input=json.dumps(payload),capture_output=True,text=True)
        if p.returncode:raise RuntimeError('V3-Länderkatalog-Commit fehlgeschlagen: '+p.stderr.strip())
        ref=json.loads(p.stdout)['commit']['sha']
    else:
        require(base64.b64decode(existing['content'])==raw,'Vorhandener anderer V3-Katalog; keine unerlaubte Aktualisierung')
        ref=v1.api(f'repos/{repo}/git/ref/heads/main')['object']['sha']
    require(re.fullmatch(r'[a-f0-9]{40}',ref),'Commit SHA fehlt')
    pinned=v1.api(endpoint+'?ref='+ref);require(pinned['type']=='file' and base64.b64decode(pinned['content'])==raw,'V3-Commit-Readback falsch')
    return path,ref
def main(root,publish):
    pin=json.loads((root/'source-pin.json').read_text());validate(pin);country=pin['country']
    s,m,groups=stage(root,pin);print('LOCAL V3 VERIFIED',s['count'],'packages',s['completeRectanglesBytes'],'bytes; excluded',s['unavailableCount'],'partial',flush=True)
    if not publish:return
    require(os.getenv('GITHUB_ACTIONS')=='true' and os.getenv('GITHUB_REPOSITORY','').lower()==REPO.lower() and os.getenv('GITHUB_EVENT_NAME') in ('workflow_dispatch','push') and os.getenv('GITHUB_REF')=='refs/heads/main' and os.getenv('PUBLISH_REQUESTED')=='true' and os.getenv('GH_TOKEN'),'Nur kontrollierter Repository-Workflow mit GITHUB_TOKEN erlaubt')
    # Never edit v1 index or release assets.
    v1.LICENSE=v1.LICENSE.replace('https://download.geofabrik.de/europe/austria-261229.osm.pbf',pin['sourceURL'])
    staging=root/'publisher';staging.mkdir(exist_ok=True);licence=staging/'QUELLEN-ODbL.txt';licence.write_text(v1.LICENSE+'Transportformat ITOSM2, verlustfrei; OSM-JSON rekonstruierbar. Edition surface-mp-v1: vollständige Originalrelationen der Wasserflächen.\n',encoding='utf8')
    if s.get('geometryComplete') is False:
        require(country=='BG' and m.get('geometryComplete') is False,'Ungeklärte Geometrie nicht ausdrücklich freigegeben')
        with licence.open('a',encoding='utf8') as f:
            f.write('Bulgarien: 3 nicht eindeutig rekonstruierbare Wasserrelationen (OSM 18142180, 19437230, 19437231); Originalobjekte und Referenzen unverändert erhalten. Keine abgeleiteten Wasserflächen für diese Relationen. Geometrievollständigkeit: nein; siehe unresolvedGeometry im Länderkatalog.\n')
    entries=[{**{k:v for k,v in e.items() if k not in ('inputs','inputRawBytes','inputBytes','inputRecords','duplicateRecordsRemoved')},'land':country,'kontinent':'EU','repository':REPO} for e in m['pakete']]
    final={**m,'veroeffentlicht':True,'edition':'surface-mp-v1','sourcePin':pin,'land':country,'kontinent':'EU','downloadBytes':s['completeRectanglesBytes'],'cacheBytes':s['completeRectanglesBytes'],'unavailableCount':s['unavailableCount'],'pakete':entries}
    path=staging/('manifest-v3-'+country.lower()+'.json');path.write_text(json.dumps(final,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf8')
    proof=json.loads((root/'v3-local-proof.json').read_text())
    require(proof['stageVerified'] and proof['public'] is False and proof['edition']=='surface-mp-v1' and proof['sourcePin']==pin and proof['country']==country and proof['wouldBeManifestSHA256']==sha(path) and proof['wouldBeManifestBytes']==path.stat().st_size,'V3 public manifest differs from independently verified dry stage')
    if country=='SK' and proof.get('capital8kmSourceCoverage') is False:
        with licence.open('a',encoding='utf8') as f:
            f.write('Slowakei: Teilabdeckung; der 8-km-Quellabdeckungsnachweis für Bratislava ist nicht erfüllt. Keine Zusage für vollständiges Stadtgebiet oder Spielstart.\n')
    rels={}
    for tag,es in sorted(groups.items()):
        paths={e['file']:root/'assets'/e['file'] for e in es};paths[licence.name]=licence;wanted={e['file']:e for e in es};wanted[licence.name]=v1.expected_from_file(licence)
        r=v1.draft(REPO,tag,wanted)
        if r['draft']:v1.upload(REPO,tag,r['id'],wanted,paths)
        rels[tag]=(r,wanted)
    for tag,(r,wanted) in rels.items():v1.promote(REPO,tag,r,wanted)
    fn,ref=commit_manifest(REPO,path,country);bb=[min(e['bbox'][0] for e in entries),min(e['bbox'][1] for e in entries),max(e['bbox'][2] for e in entries),max(e['bbox'][3] for e in entries)]
    pointer={'land':country,'kontinent':'EU','edition':'surface-mp-v1','repo':'maps-europe','ref':ref,'path':fn,'sha256':sha(path),'bytes':path.stat().st_size,'datenBytes':s['completeRectanglesBytes'],'anzahl':len(entries),'bbox':bb,'abdeckung':'teilweise' if s['unavailableCount'] else 'vollstaendig'}
    print('INDEX POINTER V3',json.dumps(pointer,ensure_ascii=False),flush=True)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf8') as f:f.write('\n```json\n'+json.dumps(pointer,ensure_ascii=False,indent=2)+'\n```\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--publish',action='store_true');a=p.parse_args();main(a.root,a.publish)

