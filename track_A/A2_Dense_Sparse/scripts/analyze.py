#!/usr/bin/env python3
"""Build all report tables and figures from the completed run's raw CSV files."""
import argparse
import collections
import csv
import json
import math
from pathlib import Path
import statistics

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

KEY = ('m','k','n','density','pattern','fmt','mode','threads','layout','tile')
COLORS = {'dense':'#225b89','csr':'#ae5029'}
MED = statistics.median


def load_csv(path):
    with path.open(newline='') as f:
        data=list(csv.DictReader(f))
    for r in data:
        for k in ('m','k','n','threads','nnz','active_rows_b','trial','tile','reps','order','seed'):
            if k in r: r[k]=int(r[k])
        for k in ('density','seconds','gbps','max_sample_abs_error'):
            if k in r: r[k]=float(r[k])
    return data


def write_csv(path, rows):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def quartiles(values):
    a=sorted(values)
    def q(p):
        pos=(len(a)-1)*p
        i=int(pos)
        return a[i]+(pos-i)*(a[min(i+1,len(a)-1)]-a[i])
    return q(.25),q(.75)


def kernel_metrics(r):
    m,k,n=r['m'],r['k'],r['n']
    if r['fmt']=='dense':
        return 2*m*k*n,4*(m*k+k*n+m*n),4*(m*k+k*n+m*n)
    storage=8*r['nnz']+4*(m+1)+4*m*n
    return 2*r['nnz']*n,storage+4*r['active_rows_b']*n,storage+4*k*n


def summarize(raw):
    groups=collections.defaultdict(list)
    for r in raw:
        groups[tuple(r[k] for k in KEY)].append(r)
    rows=[]
    for key,samples in groups.items():
        r=dict(zip(KEY,key))
        base=samples[0]
        vals=[s['seconds'] for s in samples]
        lo,hi=quartiles(vals)
        r.update(groups=base['groups'],nnz=base['nnz'],actual_density=base['nnz']/(r['m']*r['k']),
                 trials=len(vals),seconds=MED(vals),q25_s=lo,q75_s=hi,
                 max_sample_abs_error=max(s['max_sample_abs_error'] for s in samples))
        if r['fmt']=='convert':
            r.update(flops='',model_bytes='',footprint_bytes='',ai='',gflops='',model_gbps='')
        else:
            f,b,ws=zip(*(kernel_metrics(s) for s in samples))
            ai=[x/y for x,y in zip(f,b)]
            r.update(flops=f[0],model_bytes=MED(b),footprint_bytes=ws[0],ai=MED(ai),
                     gflops=MED([x/t/1e9 for x,t in zip(f,vals)]),
                     model_gbps=MED([x/t/1e9 for x,t in zip(b,vals)]))
        rows.append(r)
    return sorted(rows,key=lambda r:tuple(r[k] for k in KEY)),groups


def paired(groups, row):
    return {v['trial']:v['seconds'] for v in groups[tuple(row[k] for k in KEY)]}


def get_group(rows,tag):
    return [r for r in rows if tag in r['groups'].split('+')]


def shape(r):
    return (r['m'],r['k'],r['n'])


def label(dims):
    return ' × '.join(map(str,dims))


def density_tables(rows, groups):
    pool=collections.defaultdict(dict)
    for r in rows:
        if 'density' in r['groups'] or r['fmt']=='convert':
            pool[(shape(r),r['pattern'],r['density'])][r['fmt']]=r
    pairs=[]
    for (dims,pat,d),parts in sorted(pool.items()):
        dn,sp,cn=[parts[x] for x in ['dense','csr','convert']]
        dense,csr,conv=[paired(groups,x) for x in (dn,sp,cn)]
        ratios=[dense[t]/csr[t] for t in dense]
        deltas=[dense[t]-csr[t] for t in dense]
        diff=MED(deltas)
        one_times=[conv[t]+csr[t] for t in dense]
        one_ratios=[dense[t]/(conv[t]+csr[t]) for t in dense]
        one_lo,one_hi=quartiles(one_ratios)
        ratio=MED(ratios)
        lo,hi=quartiles(ratios)
        pairs.append(dict(m=dims[0],k=dims[1],n=dims[2],pattern=pat,density=d,
                   actual_density=dn['actual_density'],nnz=dn['nnz'],threads=dn['threads'],
                   dense_ms=dn['seconds']*1e3,csr_ms=sp['seconds']*1e3,
                   dense_lo_ms=dn['q25_s']*1e3,dense_hi_ms=dn['q75_s']*1e3,
                   csr_lo_ms=sp['q25_s']*1e3,csr_hi_ms=sp['q75_s']*1e3,
                   kernel_speedup=ratio,ratio_q25=lo,ratio_q75=hi,paired_saving_ms=diff*1e3,
                   convert_ms=cn['seconds']*1e3,
                   one_use_speedup=MED(one_ratios),one_use_ms=1000*MED(one_times),
                   one_use_q25=one_lo,one_use_q75=one_hi,
                   uses_to_win=math.floor(cn['seconds']/diff)+1 if diff>0 else 'never',
                   winner='csr' if ratio>1 else 'dense' if ratio<1 else 'tie'))
    return pairs


def crossover(rows):
    out=[]
    for key,data in collect(rows,lambda r:(shape(r),r['pattern'])).items():
        dims,pat=key
        pts=sorted(data,key=lambda r:r['actual_density'])
        events=[]
        for r in pts:
            if r['winner']=='tie':
                events.append(('sampled tie',r,r,r['actual_density']))
        for a,b in zip(pts,pts[1:]):
            if a['winner']==b['winner'] or 'tie' in (a['winner'],b['winner']):
                continue
            x,y=a['actual_density'],b['actual_density']
            frac=(1-a['kernel_speedup'])/(b['kernel_speedup']-a['kernel_speedup'])
            events.append((a['winner']+' to '+b['winner'],a,b,x+frac*(y-x)))
        if not events:
            events=[('no switch; '+pts[0]['winner']+' wins sampled range',pts[0],pts[-1],'')]
        for status,a,b,estimate in events:
            out.append(dict(m=dims[0],k=dims[1],n=dims[2],pattern=pat,threads=a['threads'],
                       status=status,low_density=a['actual_density'],high_density=b['actual_density'],
                       low_speedup=a['kernel_speedup'],high_speedup=b['kernel_speedup'],
                       interpolated_density=estimate,
                       endpoint_iqr_touches_one=any(x['ratio_q25']<=1<=x['ratio_q75'] for x in [a,b])))
    return out


def collect(rows, by):
    pooled=collections.defaultdict(list)
    for r in rows: pooled[by(r)].append(r)
    return pooled


def comparisons(rows,groups):
    speeds=[]
    checkpoints=[]
    def compare(base,cand):
        a,b=paired(groups,base),paired(groups,cand)
        v=[a[t]/b[t] for t in a]
        return (MED(v),*quartiles(v))
    def record(name,base,cand,control,change):
        v,lo,hi=compare(base,cand)
        checkpoints.append(dict(case=name,m=cand['m'],k=cand['k'],n=cand['n'],fmt=cand['fmt'],
                           pattern=cand['pattern'],density=cand['actual_density'],baseline=control,
                           variant=change,baseline_ms=base['seconds']*1000,variant_ms=cand['seconds']*1000,
                           speedup=v,q25=lo,q75=hi,outcome='loss' if v<1 else 'tie' if v==1 else 'gain'))
    for (dims,fmt),part in collect(get_group(rows,'speed'),lambda r:(shape(r),r['fmt'])).items():
        base=next(r for r in part if r['mode']=='scalar' and r['threads']==1)
        for r in part:
            speed,lo,hi=compare(base,r)
            speeds.append(dict(m=dims[0],k=dims[1],n=dims[2],fmt=fmt,threads=r['threads'],
                          mode=r['mode'],baseline_ms=1000*base['seconds'],time_ms=1000*r['seconds'],
                          speedup=speed,q25=lo,q75=hi))
        if dims[0]<=32:
            base=next(r for r in part if r['mode']=='simd' and r['threads']==1)
            cand=max((r for r in part if r['mode']=='simd'),key=lambda r:r['threads'])
            if base is not cand:
                record('small matrix threading',base,cand,'SIMD 1 thread',f"SIMD {cand['threads']} threads")
    for fmt,part in collect(get_group(rows,'layout'),lambda r:r['fmt']).items():
        record('strided B and C',next(r for r in part if r['layout']=='row'),
               next(r for r in part if r['layout']=='col'),'row-major','column-major')
    for fmt,part in collect(get_group(rows,'tile'),lambda r:r['fmt']).items():
        base=next(r for r in part if r['tile']==0)
        for cand in part:
            if cand['tile']:
                record('column tiling',base,cand,'unblocked',str(cand['tile']))
    return speeds,checkpoints


def plots(figdir,rows,pairs,cross,speeds,bws,roof):
    plt.rcParams.update({'font.size':9,'axes.spines.top':False,'axes.spines.right':False,
                         'axes.grid':True,'grid.alpha':.18,'savefig.dpi':180})
    def save(fig,name):
        fig.savefig(figdir/(name+'.png'),bbox_inches='tight')
        plt.close(fig)
    panels=sorted(collect(pairs,lambda r:(shape(r),r['pattern'])).items())
    fig,axes=plt.subplots(2,2,figsize=(10,7),constrained_layout=True)
    for ax,((dims,pat),pts) in zip(axes.flat,panels):
        pts.sort(key=lambda r:r['actual_density'])
        x=[r['actual_density']*100 for r in pts]
        for fmt,col in COLORS.items():
            ax.plot(x,[r[fmt+'_ms'] for r in pts],'.-',label=fmt.upper(),color=col)
            ax.fill_between(x,[r[fmt+'_lo_ms'] for r in pts],[r[fmt+'_hi_ms'] for r in pts],color=col,alpha=.16)
        for c in cross:
            if dims==shape(c) and pat==c['pattern'] and c['interpolated_density']!='':
                ax.axvspan(100*c['low_density'],100*c['high_density'],color='#757c78',alpha=.10)
                ax.axvline(100*c['interpolated_density'],color='#444444',ls=':',lw=1)
        ax.set(xscale='log',yscale='log',xlabel='Actual density (%)',ylabel='Kernel time (ms)',
               title=f'{label(dims)}  /  {pat}')
        ax.legend()
    save(fig,'01_density')
    fig,axes=plt.subplots(2,2,figsize=(9,6),constrained_layout=True)
    for ax,((dims,fmt),part) in zip(axes.flat,sorted(collect(speeds,lambda r:(shape(r),r['fmt'])).items())):
        for mode,col in [('scalar','#225b89'),('simd','#ae5029')]:
            ps=sorted([p for p in part if p['mode']==mode],key=lambda p:p['threads'])
            x=[p['threads'] for p in ps]
            ax.plot(x,[p['speedup'] for p in ps],'.-',label=mode.upper(),color=col)
            ax.fill_between(x,[p['q25'] for p in ps],[p['q75'] for p in ps],alpha=.18,color=col)
        ax.axhline(1,color='gray',ls=':')
        ax.set(xticks=x,xlabel='Threads',ylabel='Speedup vs. scalar, 1 thread',title=f'{fmt.upper()}  /  {label(dims)}')
        ax.legend()
    save(fig,'02_speedup')
    fig,ax=plt.subplots(figsize=(7.7,4.3),constrained_layout=True)
    for fmt,col in COLORS.items():
        ps=sorted([p for p in get_group(rows,'cache') if p['fmt']==fmt],key=lambda p:p['m'])
        ax.plot([p['footprint_bytes']/2**20 for p in ps],[p['gflops'] for p in ps],'.-',label=fmt.upper(),color=col)
    for size,name in [(32/1024,'L1d'),(.5,'L2'),(16,'L3')]:
        ax.axvline(size,ls=':',color='gray')
        ax.text(size,1.01,name,transform=ax.get_xaxis_transform(),ha='center',fontsize=8)
    ax.set(xscale='log',xlabel='Allocated kernel working set (MiB)',ylabel='Executed GFLOP/s')
    ax.legend()
    save(fig,'03_cache')
    counts=sorted(set(p['threads'] for p in roof))
    fig,axes=plt.subplots(1,len(counts),squeeze=False,figsize=(5*len(counts),4.2),constrained_layout=True)
    for ax,t in zip(axes.flat,counts):
        ps=[r for r in roof if r['threads']==t and r['ai']>0]
        bw=bws[t]; peak=ps[0]['peak_gflops']
        xmin=min(.05,min(p['ai'] for p in ps)*.7)
        xmax=max(64,max(p['ai'] for p in ps)*1.5,peak/bw*2)
        xx=[xmin,max(xmin,min(xmax,peak/bw)),xmax]
        ax.plot(xx,[min(bw*x,peak) for x in xx],color='#333333',label='Modeled roof')
        for fmt,col in COLORS.items():
            sel=[r for r in ps if r['fmt']==fmt]
            ax.scatter([r['ai'] for r in sel],[r['gflops'] for r in sel],s=18,alpha=.65,label=fmt.upper(),color=col)
        ax.set(xscale='log',yscale='log',xlabel='Modeled arithmetic intensity (FLOP/byte)',
               ylabel='Executed GFLOP/s',title=f'{t} thread(s)')
        ax.legend()
    save(fig,'04_roofline')
    fig,axes=plt.subplots(1,2,figsize=(9,4),constrained_layout=True)
    for ax,key,tag,order in [(axes[0],'layout','layout',['row','col']),(axes[1],'tile','tile',[0,16,64,256])]:
        for fmt,col in COLORS.items():
            ps={r[key]:r for r in get_group(rows,tag) if r['fmt']==fmt}
            x=range(len(order))
            ax.plot(x,[ps[i]['seconds']*1000 for i in order],'.-',label=fmt.upper(),color=col)
        ax.set(xticks=list(x),xticklabels=[('off' if i==0 else str(i)) for i in order],yscale='log',
               xlabel='B and C storage order' if tag=='layout' else 'Output-column tile (FP32 elements)',ylabel='Kernel time (ms)')
        ax.legend()
    save(fig,'05_layout_tiles')
    fig,axes=plt.subplots(2,2,figsize=(9,6.5),constrained_layout=True)
    for ax,((dims,pat),pts) in zip(axes.flat,panels):
        x=[p['actual_density']*100 for p in pts]
        for key,title,col in [('kernel_speedup','Prebuilt CSR','#225b89'),('one_use_speedup','Convert + one use','#ae5029')]:
            ax.plot(x,[p[key] for p in pts],'.-',label=title,color=col)
        ax.axhline(1,color='#555555',ls=':')
        ax.set(xscale='log',yscale='log',xlabel='Actual density (%)',ylabel='Dense time / sparse path time',
               title=f'{label(dims)}  /  {pat}')
        ax.legend()
    save(fig,'06_conversion')


def analyze(out):
    cfg=json.loads((out/'manifest.json').read_text())['config']
    raw=load_csv(out/'raw.csv')
    bandwidth=load_csv(out/'bandwidth.csv')
    rows,groups=summarize(raw)
    bgroup=collect(bandwidth,lambda r:r['threads'])
    expected=set(range(1,cfg['trials']+1))
    exp_keys={tuple(c[k] for k in KEY) for c in cfg['plan']}
    if set(groups)!=exp_keys or set(bgroup)!=set(cfg['counts']):
        raise ValueError('Incomplete or unexpected configurations')
    for samples in [*groups.values(),*bgroup.values()]:
        if {r['trial'] for r in samples}!=expected or len(samples)!=len(expected):
            raise ValueError('Incomplete or duplicate trials')
    tables=out/'processed'; figs=out/'figures'
    tables.mkdir(exist_ok=True); figs.mkdir(exist_ok=True)
    bws={t:MED(r['gbps'] for r in part) for t,part in bgroup.items()}
    roof=[]
    for r in rows:
        if r['fmt']=='convert' or r['mode']!='simd' or r['threads'] not in (1,max(cfg['counts'])):
            continue
        peak=2*8*2*cfg['base_ghz']*r['threads']
        mem=bws[r['threads']]*r['ai']
        ceiling=min(peak,mem)
        roof.append(dict(**r,bw_gbps=bws[r['threads']],peak_gflops=peak,roof_gflops=ceiling,
                         fraction_of_model=r['gflops']/ceiling if ceiling else '',
                         modeled_region='bandwidth' if mem<peak else 'compute'))
    pairs=density_tables(rows,groups)
    cross=crossover(pairs)
    speeds,checkpoints=comparisons(rows,groups)
    for p in pairs:
        if p['kernel_speedup']>1 and p['one_use_speedup']<1:
            checkpoints.append(dict(case='one-use conversion reverses kernel win',m=p['m'],k=p['k'],n=p['n'],
                         fmt='csr',pattern=p['pattern'],density=p['actual_density'],baseline='dense',
                         variant='convert + CSR',baseline_ms=p['dense_ms'],variant_ms=p['one_use_ms'],
                         speedup=p['one_use_speedup'],q25=p['one_use_q25'],q75=p['one_use_q75'],outcome='loss'))
    for name,data in [('summary',rows),('density_pairs',pairs),('crossovers',cross),('speedups',speeds),
                      ('roofline',roof),('checkpoints',checkpoints),
                      ('bandwidth',[dict(threads=t,median_gbps=v,q25_gbps=quartiles([r['gbps'] for r in bgroup[t]])[0],
                       q75_gbps=quartiles([r['gbps'] for r in bgroup[t]])[1]) for t,v in sorted(bws.items())])]:
        write_csv(tables/(name+'.csv'),data)
    plots(figs,rows,pairs,cross,speeds,bws,roof)
    print(f'{len(raw)} matrix trial rows, {len(bandwidth)} bandwidth trials, seven tables and six figures.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    analyze(p.parse_args().out)
