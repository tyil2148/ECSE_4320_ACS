"""Generate compact, exact lookups for the questions in the report."""
from pathlib import Path

def make_guide(out: Path, data, c):
    n=max(c["sizes"])
    lines=["# Results for the report", "",
           "These are measured medians across trials. Brackets show the minimum and maximum.",
           "Use the CSVs for full precision. Percentages are in percent units.", ""]
    def block(name, cols):
        lines.extend(["## "+name, "", "| "+" | ".join(cols)+" |", "|"+"---|"*len(cols)])
    def row(items):
        lines.append("| "+" | ".join(str(x) for x in items)+" |")
    def interval(r,k,fmt=".2f"):
        return f"{r[k]:{fmt}} [{r[k+'_min']:{fmt}}, {r[k+'_max']:{fmt}}]"
    block(f"Space and accuracy at {n:,} keys",["Filter","Bits setting","Target %","Bytes",
           "Bits/key","FPR %","Passes","Build ms"])
    for r in data:
        if r["stage"]=="build" and r["n"]==n:
            row([r["filter"],r["param"],r["target_pct"] or "extra",int(r["bytes"]),
                 f"{r['bpe']:.4f}",interval(r,"fpr_pct",".5f"),
                 f"{r['meets_target_sum']}/{r['trials']}" if r["target_pct"] else "–",
                 interval(r,"build_ms")])
    lines.extend(["","The bits setting is design bits per key for Bloom and fingerprint width for the other filters.",
                  "Passes count trials at or below the target. Extra widths have no assigned target.", ""])
    block("Lookup at the 1% settings",["Filter","Keys","Negative %","Threads","Million/s","p95 ns","p99 ns","Speedup"])
    for r in data:
        if r["stage"]=="lookup" and r["target_pct"]==1 and (r["n"]==n or
                (r["negative_pct"]==90 and r["threads"]==1)):
            row([r["filter"],r["n"],r["negative_pct"],r["threads"],interval(r,"mops"),
                 *[interval(r,k,".1f") if k in r else "–" for k in ("p95_ns","p99_ns")],
                 interval(r,"speedup")])
    lines.extend(["","Speedups use each trial’s single-thread baseline at the same size and mix.", ""])
    block("Cuckoo updates at 10 bits",["Load requested %","Actual %","Prefill failures (sum)",
         "Accepted million/s","Deleted million/s","Kicks/attempt","Failed %","Batch failures (sum)"])
    for r in data:
        if r["stage"]=="update" and r["filter"]=="Cuckoo" and r["param"]==10:
            row([r["load_pct"],f"{r['occupancy_pct']:.4f}",r["prefill_failures_sum"],
                 interval(r,"insert_mops"),interval(r,"delete_mops"),f"{r['kicks_per_attempt']:.4f}",
                 f"{r['fail_pct']:.3f}",r["failures_sum"]])
    lines.extend(["","For all widths and Bloom insert throughput see processed/update.csv.",
                  "Raw latency counts are in raw/<job>/latency.csv.", ""])
    (out/"report_values.md").write_text("\n".join(lines),encoding="utf-8")
