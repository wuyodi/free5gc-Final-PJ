from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).parent/'k8s'))
import demo

class DemoTest(unittest.TestCase):
    def test_stops_after_failed_stage_even_with_zero_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            def command(args, **kwargs):
                Path(args[-1]).write_text(json.dumps({'passed':False}))
                return SimpleNamespace(returncode=0)
            with patch.object(demo.subprocess,'run',side_effect=command) as run:
                result=demo.run(Path(tmp)/'new')
            self.assertFalse(result['passed'])
            self.assertEqual(run.call_count,1)
            self.assertEqual(len(result['stages']),1)

    def test_existing_directory_never_launches_fault(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(demo.subprocess,'run') as run:
            with self.assertRaises(FileExistsError): demo.run(Path(tmp))
            run.assert_not_called()

    def test_every_stage_must_exit_successfully(self):
        with tempfile.TemporaryDirectory() as tmp:
            def command(args, **kwargs):
                Path(args[-1]).write_text(json.dumps({'passed':True}))
                return SimpleNamespace(returncode=0)
            with patch.object(demo.subprocess,'run',side_effect=command) as run:
                result=demo.run(Path(tmp)/'new')
            self.assertTrue(result['passed'])
            self.assertEqual(run.call_count,len(demo.STAGES))
