#!/usr/bin/env python3
"""Regenerate all tables and plots from a completed run without rerunning measurements."""
import csv
import json
import math
import os
import sys
from collections import defaultdict,Counter
from pathlib import Path
from statistics import median
os.environ['MPLBACKEND']='Agg'
import matplotlib.pyplot as plt

EVENTS=['cycles','cache_refs','cache_misses','llc_load_misses']
WORK=['lookup','insert','update','mixed']
TITLES=dict(lookup='Lookup only',insert='Insert only',update='80% updates',
            mixed='70% reads, 30% updates',hot='Hot keys',counter='Independent counters')
STYLES={'global':('#16466b','o','Global'),'striped':('#be491e','s','Striped'),
        'packed':('#16466b','o','Packed'),'padded':('#be491e','s','Padded')}

def write(path,rows):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)

def quantile(values,q):
    data=sorted(values)
    pos=(len(data)-1)*q
    i=int(pos)
    return data[i]+(pos-i)*(data[math.ceil(pos)]-data[i])

def summarize(out):
    plan=json.loads((out/'plan.json').read_text())
    with (out/'raw.csv').open() as f: rows=list(csv.DictReader(f))
    if not rows or len(rows)!=len(plan): raise ValueError('Incomplete experiment. Resume the run first.')
    groups=defaultdict(list)
    statuses=Counter()
    for row,job in zip(rows,plan):
        if any(str(v)!=row[k] for k,v in job.items()): raise ValueError('Trial differs from plan')
        w,d,n,p=job['workload'],job['design'],job['keys'],job['threads']
        if int(row['ops'])!=job['requested_ops'] or int(row['elapsed_ns'])<=0:
            raise ValueError('Wrong operation count or duration')
        if w!='counter' and (int(row['samples'])!=(int(row['ops'])+127)//128 or
                int(row['p95_ns'])>int(row['p99_ns'])): raise ValueError('Invalid latency samples')
        row['mops']=int(row['ops'])*1000/int(row['elapsed_ns'])
        groups[w,n,p,d].append(row)
        for e in EVENTS:
            statuses[e,row[e+'_status']]+=1
    data={}
    for (w,n,p,d),g in sorted(groups.items()):
        rates=[r['mops'] for r in g]
        r=dict(workload=w,keys=n,threads=p,design=d,trials=len(g),mops=median(rates),
               q1_mops=quantile(rates,.25),q3_mops=quantile(rates,.75))
        for q in ('p95_ns','p99_ns','samples'):
            r[q]=median([int(x[q]) for x in g]) if w!='counter' else None
        for e in EVENTS:
            valid=[x for x in g if x[e+'_status']=='ok' and x[e]]
            r[e+'_trials']=len(valid)
            # Avoid comparing partial collections against full medians.
            r[e+'_per_op']=median([float(x[e])/int(x['ops']) for x in g]) if len(valid)==len(g) else None
            r[e+'_min_coverage']=min([float(x[e+'_coverage']) for x in valid],default=None)
        data[w,n,p,d]=r
    for (w,n,p,d),r in data.items():
        speed=r['mops']/data[w,n,1,d]['mops']
        r['speedup']=speed
        r['efficiency']=speed/p
        r['effective_serial_fraction']=(1/speed-1/p)/(1-1/p) if p>1 else None
        base='packed' if w=='counter' else 'global'
        r['vs_baseline']=r['mops']/data[w,n,p,base]['mops']
        if w=='hot':
            r['hot_vs_uniform']=r['mops']/data['mixed',n,p,d]['mops']
        else: r['hot_vs_uniform']=None
    dest=out/'processed'
    dest.mkdir(exist_ok=True)
    write(dest/'summary.csv',list(data.values()))
    write(dest/'event_status.csv',[dict(event=e,status=s,trials=c) for (e,s),c in sorted(statuses.items())])
    threads=sorted({k[2] for k in groups})
    sizes=sorted({k[1] for k in groups if k[0]=='mixed'})
    focus=[data[w,sizes[-1],threads[-1],d] for w in WORK+['hot'] for d in ['global','striped']]
    focus.extend([data['counter',0,threads[-1],d] for d in ['packed','padded']])
    write(dest/'report_rows.csv',focus)
    return data,threads,sizes

def figures(out,data,threads,sizes):
    dest=out/'plots'
    dest.mkdir(exist_ok=True)
    plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,
                         'axes.spines.left':False,'axes.spines.bottom':False,
                         'axes.titleweight':'bold','axes.titlepad':9,'axes.labelcolor':'#314456'})
    def panel(ax,w,n,field,label,title=None):
        for d in (['packed','padded'] if w=='counter' else ['global','striped']):
            color,mark,name=STYLES[d]
            values=[data[w,n,t,d] for t in threads]
            series=[r[field] for r in values]
            ax.plot(threads,series,color=color,marker=mark,label=name,lw=2,ms=5)
            if field=='mops':
                ax.fill_between(threads,[r['q1_mops'] for r in values],
                                [r['q3_mops'] for r in values],color=color,alpha=.14)
        if field=='speedup': ax.axhline(1,color='#667788',lw=1,ls=':')
        ax.set(title=title or TITLES[w],xlabel='Worker threads',ylabel=label,xticks=threads)
        ax.grid(axis='y',color='#dde3ea',lw=.8)
        ax.set_axisbelow(True)
        ax.set_ylim(bottom=0)
    def save(fig,axs,file,separate=False):
        if separate:
            for ax in axs.flat: ax.legend(frameon=False,fontsize=9)
            fig.tight_layout(pad=1.2)
        else:
            lines,names=axs.flat[0].get_legend_handles_labels()
            fig.legend(lines,names,loc='upper center',ncol=2,frameon=False)
            fig.tight_layout(rect=(0,0,1,.94),pad=1.3)
        fig.savefig(dest/(file+'.png'),dpi=185,facecolor='white')
        plt.close(fig)
    for n in sizes:
        for field,label in [('mops','Million ops/s'),('speedup','Speedup (×)'),
                            ('p95_ns','p95 latency (ns)'),('p99_ns','p99 latency (ns)')]:
            fig,axs=plt.subplots(2,2,figsize=(9,5.7))
            for ax,w in zip(axs.flat,WORK): panel(ax,w,n,field,label)
            save(fig,axs,f'{field}_{n}')
    n=sizes[-1]
    fig,axs=plt.subplots(1,2,figsize=(9,3.4))
    panel(axs[0],'mixed',n,'p95_ns','Latency (ns)','Mixed workload, p95')
    panel(axs[1],'mixed',n,'p99_ns','Latency (ns)','Mixed workload, p99')
    save(fig,axs,'tails',True)
    fig,axs=plt.subplots(1,2,figsize=(9,3.6))
    panel(axs[0],'hot',n,'mops','Million ops/s','90% routed to 16 keys')
    panel(axs[1],'counter',0,'mops','Million increments/s','One counter per worker')
    save(fig,axs,'sharing',True)
    fig,axs=plt.subplots(1,len(sizes),squeeze=False,figsize=(max(4,3.55*len(sizes)),3.5))
    for ax,k in zip(axs.flat,sizes): panel(ax,'mixed',k,'mops','Million ops/s',f'{k:,} keys')
    save(fig,axs,'sizes',True)

if __name__=='__main__':
    out=Path(sys.argv[1])
    figures(out,*summarize(out))
