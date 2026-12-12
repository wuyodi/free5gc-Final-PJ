import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class UPFEntrypointTest(unittest.TestCase):
    def execute(self, exists, kind):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ip = root / "ip"
            marker = root / "deleted"
            ip.write_text('#!/bin/sh\ncase "$*" in\n'
                          f'"link show dev upfgtp") exit {0 if exists else 1};;\n'
                          f'"-o link show type gtp5g") echo "{kind}";;\n'
                          f'"link delete dev upfgtp") touch "{marker}";;\n'
                          '*) exit 2;;\nesac\n')
            ip.chmod(0o755)
            script = Path(__file__).parent / "k8s/upf-entrypoint.sh"
            result = subprocess.run(["/bin/sh", str(script), "/bin/true"],
                                    env=dict(os.environ, PATH=tmp + ":/usr/bin:/bin"), capture_output=True)
            return result.returncode, marker.exists()

    def test_absent_interface_needs_no_cleanup(self):
        self.assertEqual(self.execute(False, ""), (0, False))

    def test_stale_gtp5g_interface_removed(self):
        self.assertEqual(self.execute(True, "7: upfgtp: <UP>"), (0, True))

    def test_unrelated_interface_not_removed(self):
        self.assertEqual(self.execute(True, "8: another: <UP>"), (1, False))
