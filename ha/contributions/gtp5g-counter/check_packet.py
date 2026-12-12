#!/usr/bin/env python3
"""Run actual packet accounting C with stub kernel I/O and sanitizers."""
from pathlib import Path
import argparse
import subprocess
import tempfile
import re
from check_counter import function

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('source', type=Path)
parser.add_argument('--thread-sanitizer', action='store_true')
args = parser.parse_args()
root = args.source
functions = '\n'.join(function(root / path, signature) for path, signature in (
    ('src/pfcp/urr.c', 'struct VolumeMeasurement *get_usage_report_counter('),
    ('src/genl/genl_report.c', 'void convert_urr_to_report('),
    ('src/gtpu/encap.c', 'bool increment_and_check_counter('),
    ('src/gtpu/encap.c', 'int update_urr_counter_and_send_report(')))
fixture = Path(__file__).with_name('packet_fixture.c').read_text()
query = re.search(r'spin_lock_bh\(&urr->accounting_lock\);\s*convert_urr_to_report\(urr, report, get_usage_report_counter\(urr, true\)\);\s*spin_unlock_bh\(&urr->accounting_lock\);', (root/'src/genl/genl_report.c').read_text())
if query is None:
    raise RuntimeError('query path must protect counter selection and snapshot with accounting lock')
fixture = fixture.replace('/* QUERY */', query.group())
with tempfile.TemporaryDirectory() as tmp:
    src, binary = Path(tmp)/'packet.c', Path(tmp)/'packet'
    src.write_text(fixture.replace('/* FUNCTIONS */', functions))
    subprocess.run(['cc', '-std=c11', '-g', '-fsanitize=thread' if args.thread_sanitizer else '-fsanitize=address,undefined', '-pthread', '-fno-omit-frame-pointer', '-o', str(binary), str(src)], check=True)
    subprocess.run([str(binary)], check=True)
