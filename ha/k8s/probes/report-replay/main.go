// A zero-volume report probe restricted to the existing single-VM lab endpoints.
package main

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net"
	"os"
	"time"

	"github.com/wmnsk/go-pfcp/ie"
	"github.com/wmnsk/go-pfcp/message"
)

func packet(seid, sequence, urr uint64) ([]byte, error) {
	if seid == 0 || sequence == 0 || sequence > 0xffffff || urr == 0 || urr > 0xffffffff {
		return nil, fmt.Errorf("invalid report identity")
	}
	request := message.NewSessionReportRequest(0, 0, seid, uint32(sequence), 0,
		ie.NewReportType(0, 0, 1, 0),
		ie.NewUsageReportWithinSessionReportRequest(ie.NewURRID(uint32(urr)), ie.NewURSEQN(0xffffffff), ie.NewUsageReportTrigger(0, 0x08), ie.NewVolumeMeasurement(0x07, 0, 0, 0, 0, 0, 0)))
	raw := make([]byte, request.MarshalLen())
	return raw, request.MarshalTo(raw)
}

func run() error {
	seid := flag.Uint64("seid", 0, "lab Session local SEID")
	sequence := flag.Uint64("sequence", 0, "unused PFCP transaction sequence")
	urr := flag.Uint64("urr", 0, "existing charging URR")
	port := flag.Int("port", 0, "source port, 0 selects an ephemeral port")
	expectTimeout := flag.Bool("expect-timeout", false, "require the scoped drop to prevent a response")
	flag.Parse()
	if *port < 0 || *port > 65535 || (*port > 0 && *port < 1024) {
		return fmt.Errorf("invalid probe source port")
	}
	raw, err := packet(*seid, *sequence, *urr)
	if err != nil {
		return err
	}
	conn, err := net.DialUDP("udp4", &net.UDPAddr{IP: net.ParseIP("10.204.0.9"), Port: *port}, &net.UDPAddr{IP: net.ParseIP("10.204.0.2"), Port: 8805})
	if err != nil {
		return err
	}
	defer conn.Close()
	if err = conn.SetDeadline(time.Now().Add(2 * time.Second)); err != nil {
		return err
	}
	if _, err = conn.Write(raw); err != nil {
		return err
	}
	buffer := make([]byte, 65535)
	n, err := conn.Read(buffer)
	if err != nil {
		var networkError net.Error
		if *expectTimeout && errors.As(err, &networkError) && networkError.Timeout() {
			return json.NewEncoder(os.Stdout).Encode(map[string]any{"response_timeout": true, "request_sha256": fmt.Sprintf("%x", sha256.Sum256(raw)), "zero_volume": true})
		}
		return err
	}
	if *expectTimeout {
		return fmt.Errorf("response arrived despite requested drop")
	}
	parsed, err := message.Parse(buffer[:n])
	if err != nil {
		return err
	}
	response, ok := parsed.(*message.SessionReportResponse)
	if !ok || response.Sequence() != uint32(*sequence) || response.Cause == nil {
		return fmt.Errorf("unexpected report response")
	}
	cause, err := response.Cause.Cause()
	if err != nil {
		return err
	}
	if cause != ie.CauseRequestAccepted {
		return fmt.Errorf("report rejected: cause %d", cause)
	}
	return json.NewEncoder(os.Stdout).Encode(map[string]any{"accepted": true, "request_sha256": fmt.Sprintf("%x", sha256.Sum256(raw)), "response_sha256": fmt.Sprintf("%x", sha256.Sum256(buffer[:n])), "remote_seid": response.SEID(), "zero_volume": true})
}
func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
