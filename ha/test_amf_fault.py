import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("amf_fault", Path(__file__).parent / "lab" / "amf_fault.py")
fault = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fault)


class FaultVerdictTest(unittest.TestCase):
    def test_reply_gaps_include_missing_prefix_and_suffix(self):
        log = "[10.0] 64 bytes icmp_seq=3\n[10.1] 64 bytes icmp_seq=4\n[10.5] 64 bytes icmp_seq=8\n10 packets transmitted, 3 received\nrtt min/avg/max/mdev = 1.0/2.0/3.0/0.5 ms"
        result = fault.ping_metrics(log)
        self.assertFalse(result["reply_window_bounded"])
        self.assertEqual(result["max_consecutive_missing_replies"], 3)
        self.assertEqual(result["max_observed_reply_gap_ms"], 400)
        self.assertEqual(result["rtt_avg_ms"], 2)
        self.assertEqual(fault.ping_metrics("10 packets transmitted, 0 received")["max_consecutive_missing_replies"], 10)
        self.assertIsNone(fault.ping_metrics("")["max_consecutive_missing_replies"])

    def test_short_reply_gaps_do_not_hide_missing_tail(self):
        log = "[10.0] 64 bytes icmp_seq=1\n[10.1] 64 bytes icmp_seq=2\n10 packets transmitted, 2 received\n"
        result = fault.ping_metrics(log)
        self.assertEqual(result["max_observed_reply_gap_ms"], 100)
        self.assertFalse(result["reply_window_bounded"])
        complete = log.replace("10 packets transmitted", "[10.9] 64 bytes icmp_seq=10\n10 packets transmitted")
        self.assertTrue(fault.ping_metrics(complete)["reply_window_bounded"])
        self.assertFalse(fault.ping_metrics("")["reply_window_bounded"])

    def test_clock_adjustment_is_not_a_scheduling_stall(self):
        monitor = fault.SchedulingMonitor()
        monitor.record(100, 10)
        monitor.record(105.02, 10.02)
        self.assertEqual(monitor.data["max_sample_gap_ms"], 20)
        self.assertEqual(monitor.data["execution_gaps"], [])
        self.assertEqual(monitor.data["clock_steps"][0]["step_ms"], 5000)
        monitor.record(117.52, 22.52)
        self.assertEqual(monitor.data["execution_gaps"][0]["gap_ms"], 12500)
        self.assertEqual(len(monitor.data["clock_steps"]), 1)

    def test_ping_alone_cannot_pass(self):
        result = fault.summarize("100 packets transmitted, 100 received", "", "",
                                 "N2 backend reconnected", "")
        self.assertFalse(result["passed"])
        self.assertFalse(result["session_release_completed"])

    def test_control_recovery_without_reregistration(self):
        args = ["100 packets transmitted, 100 received", "PDU Session Release Command received",
                "", "N2 backend reconnected", "Handle Pdu Session Release Request"]
        self.assertTrue(fault.summarize(*args)["passed"])
        # UERANSIM may automatically establish a new session after our explicit release.
        self.assertTrue(fault.summarize(*args, release_ue=args[1] +
                        "Sending PDU Session Establishment Request")["passed"])

        for index, extra in [(0, None), (1, "Sending Initial Registration"),
                             (1, "Authentication Request received"),
                             (1, "Sending PDU Session Establishment Request"),
                             (2, "SCTP connection established")]:
            changed = args.copy()
            changed[index] = "100 packets transmitted, 99 received" if extra is None else changed[index] + extra
            self.assertFalse(fault.summarize(*changed)["passed"])


if __name__ == "__main__":
    unittest.main()
