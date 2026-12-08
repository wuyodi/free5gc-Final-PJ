#!/usr/bin/env python3
"""Summarize completed demo rounds without injecting faults or treating missing data as zero loss."""
import argparse
import json
from pathlib import Path
import statistics


def summarize(root):
    batch = json.loads((root / 'summary.json').read_text())
    rows = []
    for entry in batch['rounds']:
        directory = root / ('round-' + str(entry['round']))
        for file, stages in (('planned', ('amf', 'smf')), ('upf_two_ue', ('upf',)), ('relay_takeover', ('relay',))):
            path = directory / (file + '.json')
            if not path.exists() or not path.stat().st_size:
                continue
            result = json.loads(path.read_text())
            for stage in stages:
                data = result.get(stage, {}) if file == 'planned' else result
                for ue, traffic in data.get('traffic', {}).items():
                    sent, received = traffic.get('sent'), traffic.get('received')
                    # These existing probes assert the exact "300 transmitted, 300 received" string.
                    if sent is None and traffic.get('all_received') is True:
                        sent = received = 300
                    known = isinstance(sent, int) and isinstance(received, int) and 0 <= received <= sent and sent > 0
                    rows.append({'round': entry['round'], 'stage': stage, 'ue': ue,
                                 'passed': data.get('passed') is True,
                                 'sent': sent if known else None, 'received': received if known else None,
                                 'max_reply_gap_ms': traffic.get('max_observed_reply_gap_ms')})
    aggregate = {}
    for stage in ('amf', 'smf', 'upf', 'relay'):
        samples = [r for r in rows if r['stage'] == stage]
        known = [r for r in samples if r['sent'] is not None]
        sent = sum(r['sent'] for r in known)
        received = sum(r['received'] for r in known)
        gaps = [r['max_reply_gap_ms'] for r in samples if r['max_reply_gap_ms'] is not None]
        aggregate[stage] = {'ue_samples': len(samples), 'known_packet_samples': len(known),
                            'sent': sent, 'received': received,
                            'known_samples_loss_percent': 100 * (sent - received) / sent if sent else None,
                            'worst_reply_gap_ms': max(gaps) if gaps else None,
                            'median_per_ue_max_gap_ms': statistics.median(gaps) if gaps else None}
    completed = len(batch['rounds'])
    passed = sum(r['passed'] is True for r in batch['rounds'])
    return {'planned_rounds': batch['planned_rounds'], 'completed_rounds': completed, 'passed_rounds': passed,
            'observed_round_success_percent': 100 * passed / completed if completed else None,
            'all_planned_rounds_passed': batch['passed'] is True and completed == passed == batch['planned_rounds'],
            'scope': 'same VM, sequential rounds; per-UE maximum reply gaps at 100 ms probes, not exact failover latency or statistical reliability',
            'stages': aggregate, 'samples': rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = summarize(args.directory)
    with args.output.open('x') as output:
        json.dump(result, output, indent=2)
        output.write('\n')
