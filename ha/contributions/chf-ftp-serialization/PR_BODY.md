# Serialize FTP health checks with CDR uploads

Concurrent CDR uploads can issue NOOP outside the connection mutex while another upload
is awaiting an FTP response. The shared command/response stream can then deliver a response
to the wrong operation. Run connection health checks and reconnect under the same lock as
STOR/LIST, and serialize Quit with connection use during termination.

The regression test uses a real local FTP client connection and verifies that an upload
cannot issue NOOP while another operation holds the mutex. It fails on the base and passes
with the fix. Previously completed validation on the exact candidate sources:

```text
go test -race ./internal/cgf -count=3
go test -race ./internal/cgf ./internal/charging ./internal/sbi/processor
```

No dependency or public API changes. This fix does not persist CHF charging state across restart.
