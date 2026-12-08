# CHF FTP serialization contribution candidate

This local candidate isolates the FTP connection synchronization fix from the HA experiment.
This candidate is shared in the project progress branch; no official upstream CHF pull request has been published.

Base: [free5gc/chf 724a2b9d92b532958df167cba5c5fb94dd116d12](https://github.com/free5gc/chf/commit/724a2b9d92b532958df167cba5c5fb94dd116d12).
The base was verified against the official repository on 2026-12-08.

Files:

- [change.patch](change.patch): only `internal/cgf/cgf.go` and its regression test.
- [manifest.json](manifest.json): source/patch hashes and clean-base application check.
- [PR_BODY.md](PR_BODY.md): proposed reviewer-facing description.

On a separate checkout of the exact base, apply `change.patch` with `git apply --check`
followed by `git apply`, then run:

```bash
go test -race ./internal/cgf -count=3
go test -race ./internal/cgf ./internal/charging ./internal/sbi/processor
```

The candidate was applied to a temporary clean Git archive and the resulting files were
byte-for-byte identical to the previously race-tested sources. Tests were not rerun during
the concurrent traffic observation. The existing [regression evidence](../../lab/results/chf-ftp-serialization-first-20261208.json)
records the pre-fix NOOP escaping the held connection lock and the post-fix passing runs.

This does not add durable CHF state or guarantee lossless accounting. Existing FTP timeout
behavior and failed-login connection cleanup are outside this patch. Final upstream submission
still needs the repository's then-current contribution/CI checks and an explicit publishing instruction.
