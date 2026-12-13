"""Export only validated trace fields, never raw kubectl lines."""
import json, re, sys
from pathlib import Path
from collections import Counter

fields = dict(run=r'[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}',
              utc=r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z',
              event='ready|marking|begin|end|unstable_session|snapshot_blocked|saving|commit|save_failed|refused|usage_committed|usage_accepted',
              site=r'[a-zA-Z0-9_.-]+\.go:\d+', marker_sha256='[a-f0-9]{64}')
fields['last_commit_utc'] = fields['utc']

def summarize(lines):
    groups = {}
    bad = 0
    for line in lines:
        if 'SMF_HA_TRACE ' not in line:
            continue
        try:
            row = json.loads(line.split('SMF_HA_TRACE ',1)[1])
            if not isinstance(row,dict) or not {'run','seq','utc','event','active'} <= row.keys():
                raise ValueError
            for key,val in row.items():
                if key in ('seq','activity','active'):
                    if type(val) != int or val < (0 if key=='active' else 1):
                        raise ValueError
                elif key not in fields or not re.fullmatch(fields[key],val):
                    raise ValueError
            if row['event'] in ('begin','end') and 'activity' not in row:
                raise ValueError
            if row['event']=='begin' and 'site' not in row:
                raise ValueError
        except (ValueError,TypeError):
            bad += 1
            continue
        group = groups.setdefault(row['run'],{})
        if group.setdefault(row['seq'],row) != row:
            raise ValueError('conflicting duplicate trace')
    result = []
    for group in groups.values():
        events = [group[k] for k in sorted(group)]
        last = events[-1]
        pending = {}
        valid = last['seq']==len(events)
        for e in events:
            if e['event']=='begin':
                pending[e['activity']] = e['site']
            elif e['event']=='end':
                valid &= pending.pop(e['activity'],None) is not None
            valid &= len(pending)==e['active']
        result.append(dict(last_observed=last,counts=Counter(e['event'] for e in events),
                           contiguous_counts=valid,pending=pending if valid else None,tail=events[-12:]))
    return dict(malformed=bad,runs=result)

if __name__=='__main__':
    def read():
        for path in sorted(Path(sys.argv[1]).glob('smf-*.log')):
            with path.open(errors='replace') as f:
                yield from f
    report = summarize(read())
    print(json.dumps(report,indent=2))
    if not report['runs'] or report['malformed'] or any(not r['contiguous_counts'] for r in report['runs']):
        sys.exit('Missing or incomplete trace. Keep private logs for inspection.')
