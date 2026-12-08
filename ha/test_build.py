import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class LocalBuildTest(unittest.TestCase):
    def test_pinned_submodules_work_without_sibling_checkouts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / 'project'
            project.mkdir()
            script = Path(__file__).resolve().parents[1] / 'build-local-nfs.sh'
            shutil.copy(script, project)
            for nf in ('amf', 'smf', 'upf', 'nrf'):
                (project / 'NFs' / nf / 'cmd').mkdir(parents=True)
                (project / 'NFs' / nf / 'go.mod').touch()
            fakebin = root / 'bin'
            fakebin.mkdir()
            (fakebin / 'go').write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" >> "$BUILD_LOG"\n')
            (fakebin / 'go').chmod(0o700)
            log = root / 'build.log'
            result = subprocess.run(['bash', str(project / script.name)],
                env=dict(os.environ, PATH=str(fakebin) + ':' + os.environ['PATH'], BUILD_LOG=str(log)),
                capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(log.read_text().splitlines(),
                [str(project / 'NFs' / nf) for nf in ('amf', 'smf', 'upf', 'nrf')])

    def test_sibling_sources_and_fail_fast(self):
        with tempfile.TemporaryDirectory(prefix="ha build ") as directory:
            root = Path(directory)
            project = root / "free5gc-Final-PJ"
            project.mkdir()
            script = Path(__file__).resolve().parents[1] / "build-local-nfs.sh"
            shutil.copy(script, project)
            sources = ["amf-Final-PJ", "smf", "go-upf", "nrf-Final-PJ"]
            for source in sources:
                (root / source / "cmd").mkdir(parents=True)
                (root / source / "go.mod").touch()
            fakebin = root / "fakebin"
            fakebin.mkdir()
            fakego = fakebin / "go"
            fakego.write_text(
                '#!/bin/bash\nset -eu\nprintf "%s\\n" "$PWD" >> "$BUILD_LOG"\n'
                '[[ "${FAIL_SOURCE:-}" != "${PWD##*/}" ]]\n'
                '[[ "$*" == "build -mod=readonly -o "*" ./cmd" ]]\n'
                '[[ "$CGO_ENABLED" == 0 ]]\n'
            )
            fakego.chmod(0o700)
            log = root / "build.log"
            env = dict(os.environ, PATH=f"{fakebin}:{os.environ['PATH']}", BUILD_LOG=str(log))
            command = ["bash", str(project / script.name)]
            result = subprocess.run(command, env=env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(log.read_text().splitlines(), [str(root / s) for s in sources])
            log.unlink()
            result = subprocess.run(command, env=dict(env, FAIL_SOURCE="smf"), capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(log.read_text().splitlines(), [str(root / s) for s in sources[:2]])
            log.unlink()
            result = subprocess.run(command + ["--all"], env=env, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(log.exists(), "all-source preflight must precede builds")
            common = ["ausf", "udm", "udr", "pcf", "nssf", "chf"]
            for nf in common:
                (project / "NFs" / nf / "cmd").mkdir(parents=True)
                (project / "NFs" / nf / "go.mod").touch()
            result = subprocess.run(command + ["--all"], env=env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = [str(root / s) for s in sources]
            expected += [str(project / "NFs" / nf) for nf in common]
            self.assertEqual(log.read_text().splitlines(), expected)
            log.unlink()
            result = subprocess.run(command + ["--typo"], env=env, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(log.exists())
            (root / "nrf-Final-PJ" / "go.mod").unlink()
            result = subprocess.run(command, env=env, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(log.exists(), "preflight must run before building any NF")


if __name__ == "__main__":
    unittest.main()
