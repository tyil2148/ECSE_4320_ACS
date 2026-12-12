"""Deterministic tests for derived metrics. No benchmark data is written into the project."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from run import plan
from analyze import summarize,EVENTS

class Check(unittest.TestCase):
    def test_full_matrix(self):
        jobs=plan(True,[1,2,4,6,8,12],5,list(range(12)))
        self.assertEqual(len(jobs),840)
        for a,b in zip(jobs[::2],jobs[1::2]):
            self.assertNotEqual(a['design'],b['design'])
            self.assertEqual({k:v for k,v in a.items() if k!='design'},
                             {k:v for k,v in b.items() if k!='design'})
        self.assertEqual(len({(r['workload'],r['keys'],r['threads'],r['design'],r['trial'])
                              for r in jobs}),len(jobs))

    def test_metrics(self):
        jobs=plan(False,[1,2],2,[0,1])
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)
            (path/'plan.json').write_text(json.dumps(jobs))
            with (path/'raw.csv').open('w',newline='') as f:
                writer=None
                for j in jobs:
                    ops=j['requested_ops']
                    speed=j['threads'] if j['design']=='striped' else 1
                    row=dict(**j,ops=ops,elapsed_ns=ops*1000//speed,samples=(ops+127)//128,
                             p95_ns=12,p99_ns=25)
                    for k in EVENTS:
                        row.update({k:ops*3,k+'_status':'ok',k+'_coverage':.9})
                    if j['trial']==1:
                        row.update(llc_load_misses='',llc_load_misses_status='open_errno_2')
                    if not writer:
                        writer=csv.DictWriter(f,fieldnames=row)
                        writer.writeheader()
                    writer.writerow(row)
            data,_,_=summarize(path)
            r=data['mixed',10000,2,'striped']
            self.assertEqual((r['mops'],r['speedup'],r['efficiency'],r['effective_serial_fraction'],
                              r['vs_baseline'],r['cycles_per_op']),(2,2,1,0,2,3))
            self.assertEqual(r['llc_load_misses_trials'],1)
            self.assertIsNone(r['llc_load_misses_per_op'])
            self.assertEqual(data['mixed',10000,2,'global']['effective_serial_fraction'],1)
            (path/'plan.json').write_text(json.dumps(jobs[:-1]))
            with self.assertRaises(ValueError): summarize(path)
if __name__=='__main__': unittest.main()
