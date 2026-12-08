#!/usr/bin/env python3
"""Exercise actual quota lifecycle C with allocation failures and sanitizers."""
from pathlib import Path
import argparse
import subprocess
import tempfile
from check_counter import function

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('source',type=Path)
root=parser.parse_args().source
source=root/'src/pfcp/urr.c'
functions='\n'.join(function(source,signature) for signature in (
 'static void urr_context_free(', 'void urr_quota_exhaust_action(', 'void urr_reverse_quota_exhaust_action('))
fixture=Path(__file__).with_name('quota_fixture.c').read_text()
with tempfile.TemporaryDirectory() as tmp:
 src,binary=Path(tmp)/'quota.c',Path(tmp)/'quota'
 src.write_text(fixture.replace('/* FUNCTIONS */',functions))
 subprocess.run(['cc','-std=c11','-g','-fsanitize=address,undefined','-fno-omit-frame-pointer','-o',str(binary),str(src)],check=True)
 subprocess.run([str(binary)],check=True)
