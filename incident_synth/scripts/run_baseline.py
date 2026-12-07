"""Recompute the baseline into a separate report without changing delivered data."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from incident_synth.benchmark import run_benchmark

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--dataset',type=Path,required=True)
p.add_argument('--report',type=Path,required=True)
a=p.parse_args()
if a.report.resolve().is_relative_to(a.dataset.resolve()):p.error('Keep new reports outside the verified dataset')
cfg=json.loads((a.dataset/'config.json').read_text())
report=run_benchmark(a.dataset,cfg,report_path=a.report)
print(json.dumps({k:report.get(k) for k in ['status','model','train_rows','test','all_calendar_test_anchors']},indent=2))
