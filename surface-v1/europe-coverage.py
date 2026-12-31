#!/usr/bin/env python3
"""True coverage preflight: source polygon, complete cells, 8 km capital witness."""
import argparse,importlib.util,json,math
from pathlib import Path
from shapely.geometry import box
from shapely.ops import unary_union
spec=importlib.util.spec_from_file_location('prepare_water',Path(__file__).with_name('prepare-water.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
from europe_plan import PINS
PILOTS={k:(v[2],v[3],v[4],v[5]) for k,v in PINS.items()}
def main():
    p=argparse.ArgumentParser();p.add_argument('country',choices=PILOTS);p.add_argument('poly',type=Path);p.add_argument('out',type=Path);a=p.parse_args()
    dx,dy,lon,lat=PILOTS[a.country];geom=m.poly(a.poly);tiles,_=m.raster(geom,round(dx*m.SCALE),round(dy*m.SCALE))
    full=[x for x in tiles if x['vollstaendig']]
    if not full:raise ValueError('No fully covered source cells; cannot stage usable assets')
    union=unary_union([box(*x['bbox']) for x in full]);w=4000/(111195*math.cos(lat*math.pi/180));h=4000/111195
    result={'country':a.country,'sourceBounds':list(geom.bounds),'grid':[dx,dy],'fullCells':len(full),'partialCells':len(tiles)-len(full),'fractionSourcePolygon':union.area/geom.area,'capital8kmSourceCoverage':union.covers(box(lon-w,lat-h,lon+w,lat+h)),'gameplayProven':False,'coverage':'teilweise' if len(full)!=len(tiles) else 'vollstaendig'}
    with a.out.open('x') as out:json.dump(result,out,indent=2)
    print('COVERAGE PREFLIGHT',json.dumps(result),flush=True)
if __name__=='__main__':main()

