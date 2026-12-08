#!/usr/bin/env python3
"""Run the existing two-UE school demonstration, stopping at the first failure."""
import argparse
import datetime
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
STAGES = ('planned', 'upf_two_ue', 'relay_takeover')


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    summary = {'passed': False, 'started': datetime.datetime.now(datetime.timezone.utc).isoformat(),
               'scope': 'single VM, two UEs; AMF/SMF graceful handoff, UPF and relay owner faults; each stage includes post-fault control operation; not complete proposal certification',
               'stages': []}
    try:
        for stage in STAGES:
            target = output / (stage + '.json')
            print('Running ' + stage, flush=True)
            with (output / (stage + '.log')).open('x') as log:
                process = subprocess.run([sys.executable, str(HERE / (stage + '.py')), '--output', str(target)],
                                         stdout=log, stderr=subprocess.STDOUT, cwd=HERE.parent.parent)
            result = json.loads(target.read_text()) if target.exists() else {}
            passed = process.returncode == 0 and result.get('passed') is True
            summary['stages'].append({'name': stage, 'passed': passed, 'exit_code': process.returncode, 'result': target.name})
            if not passed:
                raise RuntimeError(stage + ' failed; later faults were not injected')
        summary['passed'] = True
    except Exception as error:
        summary['error'] = str(error)
    finally:
        summary['finished'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True, help='new directory; existing results are never overwritten')
    args = parser.parse_args()
    result = run(args.output_dir.resolve())
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
