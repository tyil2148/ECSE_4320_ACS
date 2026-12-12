#!/usr/bin/env python3
"""Audit a complete run, aggregate repeated trials, plot, and populate a Word copy."""
import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import median
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator
from docx import Document
from guide import make_guide
from docx.shared import Inches, Pt

ROOT=Path(__file__).resolve().parents[1]
KINDS=("Bloom","XOR","Cuckoo")
COLORS=["#11698e","#bc4b23","#14745c","#8360ad","#625143","#526273"]
MARKS=["o","s","^","D","v","P"]
WIDTHS=[8,10,12,13,16]
DIMS=["stage","filter","n","param","probes","target_pct","negative_pct","threads","load_pct"]

def require(test,message):
    if not test:
        raise ValueError(message)

def write(path,rows):
    fields=[x for x in DIMS if any(x in r for r in rows)]
    fields+=sorted(set().union(*(set(r) for r in rows))-set(fields))
    with path.open("w",newline="") as f:
        w=csv.DictWriter(f,fields)
        w.writeheader()
        w.writerows(rows)

def convert(r):
    def cast(v):
        if not isinstance(v,str):
            return v
        try:
            return int(v)
        except ValueError:
            return float(v)
    return {k:v if k in ("filter","stage") else cast(v) for k,v in r.items()}

def audit(out,manifest):
    c=manifest["config"]
    data=[]
    for idx,job in enumerate(manifest["jobs"],1):
        folder=out/"raw"/f"{idx:04d}"
        require((folder/"rows.json").exists(),f"Missing job {idx}. Resume the run first.")
        rows=[convert(r) for r in json.loads((folder/"rows.json").read_text())]
        for r in rows:
            require(r["job"]==idx and all(r[k]==job[k] for k in
                    ["filter","param","n","seed","trial","probes","target_pct"]),f"Job mismatch {idx}")
        b=rows[0]
        if job["mode"]=="update":
            require(len(rows)==1 and b["stage"]=="update" and b["load_pct"]==job["load"]
                    and b["batch"]==b["n"]//100 and b["ok"]+b.get("failures",0)==b["batch"]
                    and b["start_keys"]+b.get("prefill_failures",0)==b["n"]*job["load"]//100,
                    f"Update accounting {idx}")
            if b["filter"]=="Cuckoo":
                require(b["deleted"]==b["batch"],"Delete count")
        else:
            require(b["stage"]=="build" and b["checked"]==b["n"] and
                    b["negatives"]==c["negatives"] and 0<=b["fp"]<=b["negatives"],"Build accounting")
            require(math.isclose(b["bpe"],8*b["bytes"]/b["n"])
                    and math.isclose(b["fpr_pct"],100*b["fp"]/b["negatives"]),"Space or FPR mismatch")
            b["meets_target"]=int(b["fpr_pct"]<=b["target_pct"]) if b["target_pct"] else None
            expected={(0,1),(50,1)}|{(90,2**i) for i in range(job["threads"].bit_length())}
            require({(r["negative_pct"],r["threads"]) for r in rows[1:]}==expected
                    and len(rows)==len(expected)+1,"Missing lookup series")
            hist=defaultdict(list)
            with (folder/"latency.csv").open() as f:
                for v in csv.DictReader(f):
                    hist[int(v["negative_pct"])].append((int(v["ns"]),int(v["count"])))
            for r in rows[1:]:
                require(r["queries"]==r["passes"]*c["queries"] and r["seconds"]>0
                        and r["queries"]*(100-r["negative_pct"])<=100*r["hits"]<=100*r["queries"],
                        "Query accounting")
                if r["threads"]!=1:
                    continue
                h=hist[r["negative_pct"]]
                require(sum(v for _,v in h)==c["samples"]==r["samples"],"Histogram count")
                for p in (50,95,99):
                    count=0
                    for ns,v in h:
                        count+=v
                        if count*100>=p*r["samples"]:
                            require(r[f"p{p}_ns"]==ns,"Histogram percentile")
                            break
        data.extend(rows)
    return data

def summarize(rows,reps):
    one={(r["filter"],r["n"],r["param"],r["trial"],r["negative_pct"]):r["mops"]
         for r in rows if r["stage"]=="lookup" and r["threads"]==1}
    groups=defaultdict(list)
    for r in rows:
        if r["stage"]=="lookup":
            r["speedup"]=r["mops"]/one[r["filter"],r["n"],r["param"],r["trial"],r["negative_pct"]]
        groups[tuple(r.get(k) for k in DIMS)].append(r)
    output=[]
    for key,rs in sorted(groups.items()):
        require(sorted(r["trial"] for r in rs)==list(range(1,reps+1)),"Unpaired trials")
        result=dict(zip(DIMS,key),trials=len(rs))
        for k in sorted(set(rs[0])-set(DIMS)-{"seed","job","trial"}):
            vals=[r[k] for r in rs if r[k] is not None]
            if not vals:
                continue
            result[k]=median(vals)
            result[k+"_min"]=min(vals)
            result[k+"_max"]=max(vals)
            if k in ["fp","negatives","failures","prefill_failures","meets_target","kicks","ok"]:
                result[k+"_sum"]=sum(vals)
        output.append(result)
    return output

def select(data,**items):
    return [r for r in data if all(r.get(k)==v for k,v in items.items())]

def get(data,**items):
    rows=select(data,**items)
    require(len(rows)==1,f"Expected one row for {items}, got {len(rows)}")
    return rows[0]

def plot(out,data,c):
    plt.rcParams.update({"font.size":10,"axes.spines.top":False,"axes.spines.right":False,
                         "axes.edgecolor":"#99a8b0","text.color":"#142b37","axes.labelcolor":"#142b37",
                         "xtick.color":"#334b56","ytick.color":"#334b56","axes.titleweight":"bold"})
    target=select(data,target_pct=1)
    largest=max(c["sizes"])
    def draw(ax,rows,x,y,i,label,spread=True):
        rows=sorted(rows,key=lambda r:r[x])
        xx=[r[x] for r in rows]
        yy=[r[y] for r in rows]
        kw=dict(color=COLORS[i],marker=MARKS[i],lw=1.6,ms=5,label=label)
        if spread:
            err=[[r[y]-r[y+"_min"] for r in rows],[r[y+"_max"]-r[y] for r in rows]]
            ax.errorbar(xx,yy,yerr=err,capsize=2,elinewidth=.85,**kw)
        else:
            ax.plot(xx,yy,**kw)
    def finish(fig,axes,name,ncol=3,legend_height=.84):
        for ax in axes:
            ax.grid(axis="y",alpha=.24)
            ax.set_axisbelow(True)
            ax.margins(x=.09)
        handles,labels=axes[0].get_legend_handles_labels()
        fig.legend(handles,labels,loc="upper center",ncol=ncol,frameon=False,
                   columnspacing=1.25,handlelength=1.9)
        fig.tight_layout(rect=[0,0,1,legend_height],pad=.45,w_pad=1.25)
        fig.savefig(out/(name+".png"),dpi=230,facecolor="white")
        plt.close(fig)
    fig,ax=plt.subplots(1,2,figsize=(8.5,3.5))
    for i,k in enumerate(KINDS):
        acc=select(data,stage="build",filter=k,n=largest)
        draw(ax[0],acc,"bpe","fpr_pct",i,k,False)
        draw(ax[1],select(target,stage="lookup",filter=k,threads=1,negative_pct=90),
             "n","mops",i,k)
    for y in [5,1,.1]:
        ax[0].axhline(y,ls=":",color="#7e8589",lw=.85)
    # A linear interval around zero keeps zero-event smoke runs visible.
    ax[0].set_yscale("symlog",linthresh=.001)
    ax[0].set_yticks([0,.001,.01,.1,1,5],["0",".001",".01",".1","1","5"])
    ax[0].set_ylim(bottom=0,top=max(7,ax[0].get_ylim()[1]))
    ax[0].set(xlabel="Stored bits per key",ylabel="False positives (%)",title="Space and accuracy")
    ax[1].set_xticks(c["sizes"],[f"{n/1e6:g}M" for n in c["sizes"]])
    ax[1].set(xlabel="Stored keys",ylabel="Million lookups/s",title="90% negative, one thread")
    ax[1].set_ylim(bottom=0)
    finish(fig,ax,"space_size",legend_height=.87)
    fig,ax=plt.subplots(1,3,figsize=(8.5,3.1))
    for a,metric,title in zip(ax,["mops","p95_ns","p99_ns"],["Million lookups/s","p95 (ns)","p99 (ns)"]):
        for i,k in enumerate(KINDS):
            draw(a,select(target,stage="lookup",filter=k,n=largest,threads=1),"negative_pct",metric,i,k)
        a.set_xticks([0,50,90])
        a.set(xlabel="Negative share (%)",title=title)
        a.set_ylim(bottom=0)
    finish(fig,ax,"lookup")
    fig,ax=plt.subplots(1,2,figsize=(8.5,3.1))
    for a,metric,title in zip(ax,["mops","speedup"],["Million lookups/s","Speedup over one thread"]):
        for i,k in enumerate(KINDS):
            draw(a,select(target,stage="lookup",filter=k,n=largest,negative_pct=90),"threads",metric,i,k)
        a.set_xticks([2**i for i in range(c["max_threads"].bit_length())])
        a.set(xlabel="Read-only threads",title=title)
        a.set_ylim(bottom=0)
    finish(fig,ax,"scaling")
    fig,axes=plt.subplots(2,2,figsize=(8.5,5.25))
    metrics=["insert_mops","delete_mops","kicks_per_attempt","fail_pct"]
    titles=["Accepted inserts (millions/s)","Deletes (millions/s)","Evictions per insert attempt","Failed inserts (%)"]
    for a,metric,title in zip(axes.flat,metrics,titles):
        for i,w in enumerate(WIDTHS):
            draw(a,select(data,stage="update",filter="Cuckoo",param=w),"occupancy_pct",metric,i,f"{w} bits")
        if metric=="insert_mops":
            draw(a,select(data,stage="update",filter="Bloom"),"load_pct",metric,5,"Bloom")
        a.set_xticks([50,70,80,90,98])
        a.set_title(title)
        a.set_ylim(bottom=0)
        a.yaxis.set_major_locator(MaxNLocator(5))
    for a in axes[1,:]:
        a.set_xlabel("Starting load (%)")
    finish(fig,list(axes.flat),"updates",6,.915)

def populate(out,data,c):
    doc=Document(ROOT/"A3_Report.docx")
    for p in doc.paragraphs:
        for name in ("space_size","lookup","scaling","updates"):
            if p.text.lstrip().startswith("["+name+".png"):
                p.clear()
                for shade in p._p.xpath("./w:pPr/w:shd"):
                    shade.getparent().remove(shade)
                p.add_run().add_picture(str(out/"plots"/(name+".png")),width=Inches(6.38))
                p.paragraph_format.line_spacing=1.0
    for t in doc.tables:
        if t.cell(0,0).text!="Design":
            continue
        for i,kind in enumerate(KINDS,1):
            b=get(data,stage="build",target_pct=1,filter=kind,n=max(c["sizes"]))
            l=get(data,stage="lookup",target_pct=1,filter=kind,n=max(c["sizes"]),negative_pct=90,threads=1)
            vals=[f"{b['bpe']:.2f}",f"{b['fpr_pct']:.4f}",str(b["meets_target_sum"])+"/"+str(c["trials"]),
                  f"{b['build_ms']:.1f}",f"{l['mops']:.2f}",f"{l['p99_ns']:.0f}"]
            for col,v in enumerate(vals,1):
                cell=t.cell(i,col)
                cell.paragraphs[0].clear().add_run(v).font.size=Pt(10)
    require(len(doc.inline_shapes)==4,"Missing report figure placeholder. Restore the supplied A3_Report.docx.")
    path=out/"A3_Measured_Draft.docx"
    idx=1
    while path.exists():
        idx+=1
        path=out/f"A3_Measured_Draft_{idx}.docx"
    doc.save(path)
    return path

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    out=args.out.resolve()
    m=json.loads((out/"manifest.json").read_text())
    c=m["config"]
    raw=audit(out,m)
    summary=summarize(raw,c["trials"])
    dest=out/"processed"
    dest.mkdir(exist_ok=True)
    write(dest/"trials.csv",raw)
    for stage in ("build","lookup","update"):
        write(dest/(stage+".csv"),select(summary,stage=stage))
    (out/"plots").mkdir(exist_ok=True)
    plot(out/"plots",summary,c)
    make_guide(out,summary,c)
    from importlib.metadata import version
    (dest/"analysis_versions.json").write_text(json.dumps({
        name:version(name) for name in ["matplotlib","python-docx","numpy"]},indent=2))
    # The supplied report describes this exact protocol.
    reference = dict(sizes=[1000000,5000000,10000000], trials=5, max_threads=8,
                     negatives=5000000, queries=1000000, samples=50000, min_ms=60,
                     loads=[50,70,80,90,95,97,98], update_capacity=1000000)
    if m["profile"]=="full" and all(c.get(k)==v for k,v in reference.items()):
        path=populate(out,summary,c)
        print(f"Created {path.name}. Finish the bracketed interpretation and host details.")
    else:
        print("Smoke/custom profile: plots and CSVs only. Do not report smoke measurements.")
    print(f"Verified {len(raw)} rows across {len(m['jobs'])} jobs. Tables and plots in {out}")

if __name__=="__main__":
    main()
