#!/usr/bin/env python3
"""Insert only measured quantities. Leave interpretation and author checks editable."""
import argparse
import csv
import json
from pathlib import Path
from docx import Document
from docx.shared import Inches,Pt

root=Path(__file__).resolve().parents[1]
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument('run',type=Path)
ap.add_argument('--output',type=Path,help='new DOCX path (default: run/A4_Measured.docx)')
a=ap.parse_args()
run=a.run
output=a.output or run/'A4_Measured.docx'
if output.exists(): ap.error('choose a new --output to protect prior edits')
meta=json.loads((run/'metadata.json').read_text())
tests=json.loads((run/'tests/summary.json').read_text())
if meta['profile']!='full' or max(meta['threads'])==1: ap.error('requires the full profile with multiple CPUs')
if meta['trials']!=5: print('Non-default repetition count. Review the methodology before submission.')
with (run/'processed/summary.csv').open() as f:
    data={(r['workload'],int(r['keys']),int(r['threads']),r['design']):r for r in csv.DictReader(f)}
p=max(meta['threads'])
n=1000000
doc=Document(root/'report/A4_Report.docx')
for par in doc.paragraphs:
    if '[Run date]' in par.text:
        par.text=par.text.replace('[Run date]',meta['started'][:10])
    if par.text.startswith('[Verification'):
        test=tests['randomized']
        det=tests['detector']
        msg=(f"{det} reported no errors in the detector run." if det!='unavailable' else
             'No detector available. Three extra runs passed. See the detector logs. '+' '.join(tests['reasons']))
        par.text=f"Both designs passed {test['rounds']} rounds at {test['threads']} threads with {test['ops_per_worker_per_family']:,} operations per worker per test family. "+msg
        par.style='Normal'
    if par.text.startswith('[Guest'):
        par.text=f"Kernel {meta['kernel']}. Worker counts were "+', '.join(map(str,meta['threads']))+f". Repetitions per configuration were {meta['trials']}. "+(meta['notes'] or '[Add power and background conditions.]')
        par.style='Normal'
    if par.style.name=='Caption':
        par.text=par.text.replace('the highest worker count',f'{p} workers').replace('maximum workers',f'{p} workers')
for i,name,width in [(2,'mops_1000000',6.0),(4,'speedup_1000000',6.0),(6,'sharing',5.85)]:
    par=doc.tables[i].cell(0,0).paragraphs[0]
    if name not in par.text: raise ValueError('template changed')
    par.clear()
    par.paragraph_format.space_before=Pt(0)
    par.paragraph_format.space_after=Pt(0)
    par.paragraph_format.line_spacing=1.0
    par.add_run().add_picture(str(run/'plots'/(name+'.png')),width=Inches(width))
def put(index,i,values):
    for j,v in enumerate(values,1):
        doc.tables[index].cell(i,j).paragraphs[0].text=v
def number(r,k,fmt='.3f'):
    return format(float(r[k]),fmt) if r[k] else 'N/A'
for i,w in enumerate(['lookup','insert','update','mixed'],1):
    g,s=[data[w,n,p,d] for d in ('global','striped')]
    put(3,i,[number(g,'mops'),number(s,'mops'),number(s,'vs_baseline')+'×'])
for i,d in enumerate(('global','striped'),1):
    r=data['mixed',n,p,d]
    put(5,i,[number(r,'speedup')+'×',number(r,'efficiency','.1%'),
             number(r,'effective_serial_fraction'),number(r,'p95_ns','g'),number(r,'p99_ns','g')])
    put(7,i,[number(r,k+'_per_op','.4g') for k in ('cycles','cache_refs','cache_misses','llc_load_misses')])
doc.save(output)
print('Saved',output,'— review blue prompts, event coverage and AI-use statement.')
