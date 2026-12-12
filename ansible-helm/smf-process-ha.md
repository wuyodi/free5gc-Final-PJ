# Single-VM SMF/N4 process recovery

PR7 retains its active-backup SMF pair, named Kubernetes Lease, shared N4 VIP,
pod-local N4 agents, MongoDB ownership generations and fixed SBI Service.
This update changes the SMF source pin and its image tag. AMF/N2 and UPF source
and binaries were kept unchanged for this validation. Two kind worker containers
run inside one Docker Desktop/WSL2 Linux VM; this is process-failure validation.

## Change

The old SMF process started its CP SEID counter at zero. During parallel recovery,
new CP F-SEIDs could collide with identities still attached to other live UPF
sessions at the same shared VIP. The replacement now scans the Set's persisted
`reportFSEIDs` after promotion and before starting PFCP or SBI. It atomically
raises its allocator above those identities. The scan also includes identities
recorded before an interrupted takeover send. A failed scan stops startup.

The SMF also uses its existing service URI resolver for UDM/PCF/CHF/BSF calls
and advertises its endpoint without a full-URL `apiPrefix`, matching the existing
AMF fixture. Service status selection is preserved. An existing IPv6 rejection
test fixture now matches the multipart Content-ID it references.

## Measured on 2026-12-12

| Fault | Original sessions | Passed trials | All original N4 rule-control times |
| --- | ---: | ---: | --- |
| Active SMF SIGKILL | 1 | 2/2 | 0.208 s, 0.235 s |
| Active SMF SIGKILL | 4 | 2/2 | 0.224 s, 2.020 s |
| Active N4 agent SIGKILL | 4 | 1/1 | 5.465 s |
| SMF test requested, admission incomplete | 16 | Not injected | Not measured |

Every passing trial confirmed a different Lease holder and live replacement SMF,
HTTP success on every original SBI reference, accepted FAR modifications on every
original UPF SEID, unchanged UE IPs and references, UE ping success, unchanged
UPF PID, and zero cross-session CP F-SEID collisions. All timed captures report
zero packets dropped by the capture kernel.

The times above run from the actual pidfd-based signal timestamp to the last of
the first accepted rule-changing PFCP Session Modification responses for all
original sessions. They are control-recovery times. The later N2/UE activation
checks include deliberate idle transitions and observation calls; those recorded
times are not minimum UE outage measurements or an SLA.

The four-session baseline used PR7's original HA/N4 code with the same earlier
canonical SBI compatibility patch. Its normal control precondition passed; after
SMF SIGKILL the standby won the Lease, but the canary /modify had no success
within its 45-second probe window. The capture contains rejected takeover replies
(cause 64), and four conflicting CP F-SEID keys remained in the snapshot store.

The first agent-loss observation demonstrated UE continuity, but its initial
control probes reached the old SMF before replacement leadership was confirmed.
It is retained in the JSON as an unqualified takeover measurement. The table
uses the subsequent test that waits for the replacement Lease holder before
issuing control requests.

Simultaneous 16-UE admission initially failed before any HA fault: AMF logged
duplicate PDU requests and released sessions, leaving only 8 live AMF/SMF
sessions although 16 UE tunnel interfaces existed. That preparation is retained
as a failure, not a HA result. A retry with UERANSIM's existing `-t 5000`
admission pacing produced 15 stable AMF/SMF sessions and 15 UE tunnels; the
remaining UE was deregistered. No HA fault was injected in either preparation.
There is no passing 16-session recovery claim. No AMF/N2 source change was made.

## Versions and reproduction

- SMF: `ed5c575598f0f354185e4174b306c23c0f5eb4ca`, based on PR7's `b4a2aa8`.
- Existing UPF: `b1c2bc3e9a9dbcff9b2dcf57adbb7d5b24550507`.
- External AMF/N2 fixture: `16b976be3e90a9d5dd9fdf16a9933c05133363d8`.
- Existing charts: `84c435ad9af0a14f51f2001fb46465113b808463`.
- Kubernetes v1.33.1; Lease 5s/3s/500ms. The dedicated control-plane etcd uses
  the kind node's `/tmp` tmpfs; the SMF MongoDB uses a persistent Docker volume.

Build only the updated SMF/N4 image, replacing the example registry as needed:

```sh
git submodule update --init NFs/smf
docker build -f ansible-helm/Dockerfile.smf-ha \
  -t registry.example.net/smf:process-ha-ed5c575 NFs/smf
```

Use that unique tag in the existing PR7 HA values. Keep the current UPF and
AMF/N2 images. The example values now select the updated SMF tag.

The affected Go package tests passed with Go 1.26.2 and a dedicated MongoDB:

```sh
SMF_TEST_MONGO_URI=mongodb://test-mongo:27017 go test -count=1 \
  ./internal/context ./internal/sbi/processor ./internal/sbi/consumer \
  ./internal/util ./pkg/service ./internal/n4agent
```

See [machine-readable measurements and binary hashes](smf-process-ha-results.json).
The execution workspace retains the runner, logs, snapshots, original SBI
responses, PFCP captures, capture statistics and CSV under
`.ha-validation/smf-process-ha`.

## Scope

Validated established single-UPF IPv4 sessions and same-VM SMF/N4 agent process
loss. VM/worker loss, API partitions, UPF failure, stale-owner fencing and
in-flight PDU procedures were not validated in this change. MongoDB and the
control plane must remain available. MicroK8s installer end-to-end deployment
and burst-admission handling are outside these results.
