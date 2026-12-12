package main

import (
	"github.com/wmnsk/go-pfcp/ie"
	"github.com/wmnsk/go-pfcp/message"
	"testing"
)

func TestProbeUsesExactIdentityAndZeroUsage(t *testing.T) {
	raw, err := packet(20, 99, 3)
	if err != nil {
		t.Fatal(err)
	}
	m, err := message.Parse(raw)
	if err != nil {
		t.Fatal(err)
	}
	r := m.(*message.SessionReportRequest)
	if r.SEID() != 20 || r.Sequence() != 99 || !r.ReportType.HasUSAR() || len(r.UsageReport) != 1 {
		t.Fatal("unexpected report")
	}
	children, err := r.UsageReport[0].UsageReport()
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, child := range children {
		if child.Type == ie.VolumeMeasurement {
			v, e := child.VolumeMeasurement()
			if e != nil {
				t.Fatal(e)
			}
			if v.TotalVolume != 0 || v.UplinkVolume != 0 || v.DownlinkVolume != 0 {
				t.Fatal("nonzero usage")
			}
			found = true
		}
	}
	if !found {
		t.Fatal("missing volume")
	}
	again, _ := packet(20, 99, 3)
	if string(raw) != string(again) {
		t.Fatal("retry bytes changed")
	}
	for _, args := range [][3]uint64{{0, 1, 1}, {1, 0, 1}, {1, 1 << 24, 1}, {1, 1, 0}, {1, 1, 1 << 32}} {
		if _, err := packet(args[0], args[1], args[2]); err == nil {
			t.Fatal("invalid identity accepted")
		}
	}
}
