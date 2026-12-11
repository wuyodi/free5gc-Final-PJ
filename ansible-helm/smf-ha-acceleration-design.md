# SMF active–standby HA: design for faster failover

This proposal builds on the measurements in
[smf-ha-failover-timing.md](smf-ha-failover-timing.md). Figures marked
"estimate" are derived from those measurements and from cited documentation,
not measured.

## Where the time goes now

Medians with eager takeover, in seconds from the fault:

| Scenario | Lease | SBI | Session | Main cost |
|---|---|---|---|---|
| Worker power-off | 1.45 | 4.41 | 2.86 | About 3 s between Lease and SBI |
| API-only partition | 5.50 | 9.84 | 10.45 | Lease expiry, then about 4 s more |
| Process crash | 5.36 | 10.00 | 7.75 | Lease expiry, then worker fencing |

The 3–4 s between the new Lease holder and the first SBI response is a chain
of hops:

- The controller assigns the VIP through `kubectl exec` and sends ARP twice.
- The SMF polls for the VIP every 250 ms.
- The readiness probe runs every 1 s.
- The controller polls every 250 ms before it publishes the EndpointSlice.
- kube-proxy applies Service changes at most once per `minSyncPeriod`, 1 s
  by default ([Kubernetes](https://v1-32.docs.kubernetes.io/docs/reference/networking/virtual-ips/)).

**MongoDB is not on the critical path.** In an eager power-off run, the pass
restored the session 12 ms after it started. The time between Lease and
session is the VIP and association chain, not database work. Replacing the
database therefore does not shorten failover by itself.

## Options considered

| Option | Effect on failover time | Split-brain safety | Effort | Decision |
|---|---|---|---|---|
| **Data store** | | | | |
| MongoDB replica set | None. Removes the single point of failure. Default election takes about 10–12 s, so it must not be on the failover path ([MongoDB](https://www.mongodb.com/docs/v8.0/core/replica-set-elections/)) | Keeps generation CAS | Low | Adopt for availability |
| Mongo change-stream hot standby | Removes the per-session read during takeover. Matters only at high session counts | CAS stays authoritative | Medium | Adopt after measuring with many sessions |
| Redis Sentinel or Cluster | Failover tunable to about 1–2 s, but asynchronous replication ([Redis](https://raw.githubusercontent.com/redis/redis/8.2.1/sentinel.conf)) | Weak for fencing | Medium | Reject |
| etcd for lock and state | No gain over a Kubernetes Lease, which is already stored in etcd. Default election timeout is 1 s ([etcd](https://etcd.io/docs/v3.5/tuning/)) | Good (revision as fencing token) | Medium to high | Reject |
| JVM data grid (Hazelcast, Infinispan) | — | — | High, wrong runtime for Go | Reject |
| Embedded Raft with a witness voter | Detection without the API server, about 0.5–1 s (estimate) | Good (CheckQuorum steps down) | High | Defer |
| **Detection** | | | | |
| Shorter Lease (2 s, 1.5 s, 300 ms) | Partition and process crash: Lease about 5.5 s → about 2.2 s (estimate) | Needs UPF generation fencing first | Low | Adopt in phase 1 |
| Supervisor releases the Lease when the SMF exits | Process crash: Lease about 5.4 s → under 0.5 s, and no worker fencing (estimate) | Safe: the process is dead | Low | Adopt |
| Peer heartbeat between the two SMFs | About 0.3 s hint on power-off (estimate) | Unsafe alone. Use only to trigger confirmation or fencing | Medium | Later |
| **VIP and SBI** | | | | |
| SMF assigns the VIP and sends gratuitous ARP itself (NET_ADMIN) | 0.5–1 s in every scenario (estimate) | Needs a new fencing proof (see below) | Medium | Adopt in phase 2 |
| kube-vip or keepalived | No gain. About 3 s ARP failover reported ([kube-vip](https://kube-vip.io/docs/troubleshooting/arp/), [Red Hat](https://access.redhat.com/solutions/3101821)), and a second authority | Two leaders possible | Medium | Reject |
| SMF patches its own EndpointSlice, kube-proxy `minSyncPeriod: 0` | Up to 2 s (estimate) | Neutral | Low | Adopt |
| AMF reselection within the NF Set ([TS 23.501 5.21](https://itecspec.com/spec/3gpp-23-501-5-21-architectural-support-for-virtualized-deployments)) | Avoids the endpoint switch | Needs AMF support | High | Later |
| PFCP without a VIP, through SMF Set association ([TS 29.244 5.22](https://itecspec.com/spec/3gpp-29-244-5-22-pfcp-sessions-successively-controlled-by-different-smfs-of-an-smf-set-for-5gc)) | Small | Needs UPF report rerouting | High | Standards alignment only |

### Fencing when the controller no longer assigns the VIP

Today the SMF supersedes previous owners only after it holds the VIP,
because the controller assigns the VIP only after the old active stopped or
was fenced. If the SMF assigns the VIP itself, that proof is gone. Phase 2
replaces it with a fencing token that the UPF checks on every session write:

1. The SMF sends the ownership generation (private IE `0x8001`) on every
   Session Establishment, Modification and Deletion, not only on takeover.
2. Once a session has a recorded generation, the UPF rejects any request
   that carries an older generation or none, before changing the datapath.
   A paused or partitioned former active can no longer change a session that
   the new leader took over.
3. With the token enforced, the new leader supersedes previous owners as soon
   as it holds the Lease, with no waiting margin. Without fencing
   (`pfcp.takeoverEnterpriseId` unset), the SMF keeps the current rule:
   supersede only after the controller assigns the VIP.
4. Early Lease release on power-off still needs the controller or a
   node-power API to confirm that the worker is gone. The token stops stale
   writes but does not detect failures.

A time margin of `leaseDuration − renewDeadline` after acquiring the Lease
was rejected. It delays session takeover by 0.5–2 s and does not cover a PFCP
request that the old leader is still retransmitting.

## Target architecture

```mermaid
flowchart TB
    AMF["AMF"] --> SBI["Fixed SBI Service<br/>kube-proxy minSyncPeriod 0"]
    SBI --> EP["EndpointSlice<br/>patched by the active SMF"]
    EP --> A

    subgraph K8S["Kubernetes"]
        subgraph PA["SMF A pod"]
            SA["supervisor:<br/>releases the Lease on exit"] --> A["SMF A: active"]
        end
        subgraph PB["SMF B pod"]
            SB["supervisor"] --> B["SMF B: hot standby"]
        end
        L["Lease 2 s / 1.5 s / 300 ms"]
        A --- L
        B --- L
    end

    A -- "VIP + gratuitous ARP" --> VIP["N4 VIP"]
    VIP <-->|"PFCP with generation IE"| UPF["UPF<br/>rejects stale generations"]
    A <--> RS["MongoDB replica set"]
    RS -. "change stream" .-> B
    NODE["Node power API or lab controller"] -. "confirmed power-off:<br/>release Lease early" .-> L
```

## Phases and expected results

All values are estimates in seconds to the first SBI response. They must be
measured before the next phase.

| Phase | Changes | Power-off | Partition | Process crash |
|---|---|---|---|---|
| Now | Eager takeover | 4.4 | 9.8 | 10.0 |
| 1 | UPF generation fencing; Lease 2 s / 1.5 s / 300 ms; `minSyncPeriod: 0`; faster readiness | about 3.5 | about 5 | about 5 |
| 2 | Generation token on every PFCP session write; supervisor releases the Lease; SMF assigns the VIP and patches its EndpointSlice | about 1.5–2 | about 2.5–3 | about 1 |
| 3 | MongoDB replica set; change-stream hot standby | No change in time; removes the database single point of failure | | |
| 4 (optional) | Embedded Raft with a witness voter, replacing the Lease | about 1 | about 1 (network partition only) | under 1 |

### Measured so far

Median seconds to the first SBI 200, from `smf-ha-failover-timing.md`. The
first four rows are three runs each; the last row is ten runs with p50 / p90.
Lease timers were still 5 s, 3 s and 500 ms in every row.

| Build | Power-off | Partition | Process crash |
|---|---|---|---|
| Eager takeover (2026-12-10) | 4.41 | 9.84 | 10.00 |
| Generation fencing, controller assigns VIP and slice (2026-12-11) | 7.11 | 14.06 | 11.73 |
| Phase 2: pod-local VIP agent, SMF-written EndpointSlice (2026-12-11) | 2.92 | 6.00 | 0.97 |
| Phase 2, ten runs, p50 / p90 (2026-12-11, later session) | 1.72 / 2.25 | 5.62 / 6.17 | 0.94 / 1.23 |

- The eager and fencing rows were measured on different days and under
  different VM load, so their difference is not a cost of fencing.
- The phase 2 process-crash result meets the estimate of about 1 s.
- Partition and power-off are above the estimates because the estimates
  assumed the phase 1 Lease timers. A partition waits for the Lease, so
  shorter timers should cut it in proportion. Power-off waits about 2.3 s for
  the lab controller to confirm the stopped worker.
- Ten runs per case are done for the phase 2 build, for five faults. The two
  new faults, `docker pause` and SIGSTOP of the SMF for 20 s, have p50 / p90
  of 5.30 / 6.47 s and 6.22 / 6.36 s to the first SBI 200. In both, the old
  active self-fenced on resume in 10 of 10 runs.
- A stale-write test is done: 45 writes with a stale or missing generation
  after a takeover, 0 accepted. The generation check rejected the ones that
  arrived on a valid association (cause 64); writes from the old pod's own
  address were rejected earlier by the association check (cause 72).
- A one-hour fault-free soak with the current timers had 0 Lease holder
  changes, 0 SMF restarts and 0 failed SBI probes. The soak with 100 ms added
  API latency was not completed (the lab was changed by another job).
- The phase 1 timers (Lease 2 s / 1.5 s / 300 ms) were tried with
  `minSyncPeriod: 0` and failed the idle test: three false failovers in
  20 minutes on this lab, which has etcd read stalls of up to about 0.8 s.
  They were reverted and no fault matrix was run with them. The phase 1
  estimates in the table above remain unmeasured.
- The lab etcd runs with `--unsafe-no-fsync=true` and the Lease request
  timeout is now half of the renew deadline; neither is shown to be the cause
  of the stable hour. Host load was not controlled.
- Still not done: hundreds of sessions, other pause lengths, a stale active
  that still holds the VIP, and phase 1 timers on a host without such stalls.

Phase 1 is mostly configuration. In phase 2 the pod agent handles VIP
assignment. The lab controller can still affect worker-loss detection.
Phase 4 is worth evaluating only if phase 2 measurements
still miss the target. An API-only partition then no longer causes a
failover, because the active still has quorum.

## What to measure in each phase

- At least 10 runs per scenario, reported as p50 and p90.
- Also a run with hundreds of sessions, to size the eager pass and the hot
  standby.
- Faults closer to real failures: `docker pause` for a frozen host and
  `kill -STOP` for a hung process, in addition to `docker kill` (done, one
  pause length of 20 s).
- False failovers over a long run with 2 s Lease timers and added API server
  latency.
- Any PFCP request from a stale owner that the UPF accepts. The target count
  is zero.

## Active–backup design for a 1–2 second recovery target (proposed)

Only the active SMF serves SBI or changes UPF sessions. The backup can watch
the Lease, warm state and maintain transport connections. For a single active
failure, aim for p50 at most 1 s and p99 at most 2 s from fault injection to
a successful AMF-initiated modification of a pre-existing PDU session with
the expected change confirmed at the UPF. Measure new session creation and
full-set recovery separately. These are engineering targets. The three-run
Phase 2 medians for first SBI 200 / database session recovery were 0.97 / 1.52 s
for process exit, 2.92 / 2.41 s for worker loss and 6.00 / 6.45 s for API
partition. Neither probe measures the proposed transaction.

### Shorten the wait to acquire the Lease

Use one election loop per participant and retain the Kubernetes Lease as
the sole authority. The current SMF uses client-go v0.35.6, whose acquire
loop retries with jitter. The sidecar already withdraws the VIP and clears
the holder with a resourceVersion-checked update after SMF disconnect.
The proposed change is what wakes the backup, and what evidence permits an
early release. A watch notification by itself never grants leadership.

| Fault | Evidence and action | Expected saving |
|---|---|---|
| SMF exits | Reuse the agent release after local I/O stops. Wake the candidate when the holder becomes empty. | Skip the remaining retry interval. |
| Worker powers off | Race normal Lease expiry against a trusted out-of-band power/fence acknowledgement bound to the old node and incarnation. On positive confirmation, conditionally release the matching holder. | The faster safe path wins. A slow power controller no longer sets the minimum. |
| Only the active loses API access | Initially use short Lease expiry. Optional faster path: old SMF irrevocably stops writes and renewal for this term, drains in-flight effects, withdraws VIP, then sends the backup an authenticated one-use handoff for this exact Lease UID, holder incarnation and version. | Cooperative release can beat expiry if the independent peer channel works. Otherwise use expiry. |
| Peer unreachable, paused, or evidence ambiguous | Keep the holder until safely expired. A failed heartbeat/BFD probe can trigger a fresh read or request fencing. | Suspicion alone grants no authority. If the backup cannot reach the API, it stays passive. |

On standby, list/watch this one Lease and retain periodic GET as fallback.
Wake on an empty holder or a local expiry deadline. Compute expiry from the
last distinct record observed on a monotonic clock, as client-go does.
Re-read before acquisition. If a renewal raced the wake-up, re-arm; otherwise
use the fresh resourceVersion for a conditional update. On conflict, retry
from fresh state. On an interrupted watch, relist and conservatively re-arm.
Expiry produces no Kubernetes watch event. Preserve acquisition callbacks,
renewal bookkeeping, term transitions and cancellation in the same elector;
do not run an independent writer alongside client-go. This requires changing
the candidate loop; adding an informer to the unmodified elector is insufficient.
See the [versioned client-go implementation](https://github.com/kubernetes/client-go/blob/v0.35.6/tools/leaderelection/leaderelection.go).

Test in steps on an isolated lab: current 5 s / 3 s / 500 ms as control,
then 2 s / 1.5 s / 300 ms, then **1 s / 700 ms / 150 ms**. The SMF validator
requires whole-second Lease duration; its Lease API request timeout is half
the renew deadline (350 ms for the last profile). A 2 s Lease can consume
the entire 2 s budget before promotion. Log API latency, consecutive failed
renewals, scheduling pauses and false promotions before adopting 1 s.
Keep the old profile available for rollback across both SMFs.

### First implementation and isolated Lease measurements (2026-12-11)

The SMF branch `feat/wake-standby-on-lease-release` (`6aa42ad`) watches the named Lease
from the resourceVersion returned by GET. An empty holder wakes the backup.
A fresh read and conditional write reserve ownership. The normal client-go
elector then confirms ownership before the local I/O and VIP term begins.
The candidate also polls and checks expiry with a monotonic deadline. The Helm
branch `feat/allow-watching-smf-set-lease` (`796ad75`) grants watch on the named Lease.
The default timers are still 5 s / 3 s / 500 ms.

`TestLiveLeaseAcquisition` used generated Leases in a separate namespace on
the lab Kubernetes API via a local kubectl proxy. Each row has 10 trials.
The release cases alternated the old client-go loop and the new candidate
at matched offsets of 25–475 ms after the backup's first GET, before the
nominal 500 ms retry. The new fallback adds up to 20% jitter per retry.
The original client-go acquisition loop adds up to 120%. The comparison
therefore measures the two complete candidate implementations.

| Trigger | Lease duration | Measurement window | Median | p90 (nearest rank) | Maximum |
|---|---:|---|---:|---:|---:|
| Explicit release, polling | 5 s | Start of release request to active callback | 578.0 ms | 922.2 ms | 1057.3 ms |
| Explicit release, watch | 5 s | Start of release request to active callback | 15.4 ms | 21.8 ms | 25.6 ms |
| No release, watch with expiry | 2 s | First GET of held record to active callback | 2014.7 ms | 2019.3 ms | 2031.1 ms |
| No release, watch with expiry | 1 s | First GET of held record to active callback | 1013.7 ms | 1015.7 ms | 1018.2 ms |

The expiry trials began with a held Lease that received no more renewals.
Process termination, sidecar detection, VIP installation, PFCP, AMF retries
and session writes fall outside these intervals. The full SMF pair was running
a separate stability test on this host. WSL compilation and the isolated
trials overlapped that run, so its overlapping samples include background
load. The earlier ten-run Phase 2 process-crash medians were 0.91 s to
Lease and 0.94 s to first SBI 200, measured from fault-command dispatch.
In separate earlier two-second-timer trials, the lab recorded three holder
transitions across two consecutive ten-minute idle windows. A one-second
production profile still requires a stability test under representative load.

### SMF pair failover measurements with Watch (2026-12-11)

Both SMFs ran the Watch build `6aa42ad` with 5 s / 3 s / 500 ms timers.
The kind lab had one established UE PDU session. Timing starts at the
container runtime's recorded stop for process and worker loss, or immediately
after the firewall rule is installed for active-to-API partition.
Recovery requires SBI HTTP 200 over the AMF network path and takeover of the
original session, verified by the UPF accepting the PFCP generation update,
the successor's logs and MongoDB recording the new owner. The reported
recovery time uses the later of HTTP recovery and the confirmed takeover
in the logs. SBI gap is the time between the last successful probe before
an observed miss and the first successful probe after the misses.

| Fault | Valid runs | Recovery median | Recovery range | SBI gap median |
|---|---:|---:|---:|---:|
| SMF process crash | 3 | 0.26 s | 0.18–0.44 s | 0.41 s |
| Active worker power-off | 3 | 1.14 s | 1.12–3.07 s | 1.38 s |
| Active-to-Kubernetes API partition | 3 | 5.27 s | 5.18–5.44 s | 2.69 s |

No UE ping loss was observed across 1,054 probes in the nine valid runs.
For the slowest worker run, the controller took about 1.03 s between
confirming the worker was off and releasing its Lease. During API partition,
the old active could initially answer SBI, then self-fenced. The new active
still had to wait for Lease expiry. The initial measurement filter rejected
four trials that lacked an eager-restore marker after an UPF report
handled restoration. The runner was corrected and replacement trials fill
the table. Raw samples and logs are under
`shared-vip-validation/watch-failover-eval/`.

### Finish the transaction within the remaining time

| Work after the fault | Proposed allocation for the 2 s case |
|---|---:|
| Observe release or expiry, win conditional update, including API delay | 1,200 ms |
| Install VIP, announce address, confirm PFCP association and target-session ownership; publish/reroute SBI when safe | 450 ms |
| AMF request/retry, UPF applies modification, AMF receives success | 250 ms |
| Margin | 100 ms |

These allocations sum to 2 s and have not been measured. A 1 s result
principally targets early release. Instrument each transition separately.
Replace polling with an agent acknowledgement for VIP installation where
traces show a wait. Publish the ready endpoint immediately. Compare kube-proxy
sync settings using the actual AMF HTTP/2 connection; an EndpointSlice change
does not migrate an established connection. Give the AMF a bounded reconnect
and retry budget, with operation identity and deduplication for writes.
Retain session-generation CAS and UPF confirmation. Recover the requested
session first while other sessions are claimed in the background. Preserve
the UPF forwarding rules during the change.

### Other acceleration methods and when to use them

| Method | Where it helps | Selection criterion |
|---|---|---|
| Hot standby from checkpoints, change stream or operation log | Avoids reloading all context during promotion | Add if traces show recovery scales with session count. Check version and reconcile in-flight operations before writing. |
| Pre-established N4 associations (MPAS), or a shared association (SSET) with alternate addresses and grouped session moves | Avoids or reduces per-session signalling and VIP dependence | Requires supported procedures on both SMFs and UPF and correct report routing. |
| AMF reselection within the SMF Set, or redundant SBI proxy with preconfigured backends | Avoids per-failure EndpointSlice publication | Gate routing on current ownership; test persistent connections and proxy loss. |
| BFD / peer heartbeat, hardware fencing, watchdog | Fast path-failure hint or proof that the old writer has stopped | Only an authoritative fence can authorize early involuntary release. |
| VRRP/keepalived, kube-vip, gratuitous ARP, BGP or SDN reroute | Moves address or traffic | Use one authority for SMF ownership; measure end-to-end convergence. |
| Independent three-voter consensus, two SMFs plus a third fault domain | Removes API latency from ownership decisions | Evaluate if 1 s Lease triggers false fencing or misses the budget. Replace Kubernetes election and API-dependent endpoint switching together. Only the SMF with a committed grant can serve. An API-only partition with healthy quorum can keep the same active; report continuity separately from takeover. |
| MongoDB replica set, UDSF/external store, preloaded standby | Improves state availability and lookup latency | Keep durable ownership checks. A faster store cannot recover time already spent waiting for the Lease. |

Two applicable primary/backup studies are [Neutrino, §6.4](https://web.lums.edu.pk/~zafar/sigcomm2020.pdf)
and [L²5GC, SIGCOMM 2022](https://doi.org/10.1145/3544216.3544267).
Neutrino excludes detection time from its failure experiment. L²5GC used
local/remote replicas and replay; a handover took 134 ms with a primary 5GC
failure versus 130 ms normally. The 4 ms difference measures added procedure
latency in that test. See the [authors' experimental breakdown](https://escholarship.org/content/qt9f99k3cr/qt9f99k3cr.pdf#page=64).
Protocol references include [3GPP TS 23.527 §§4.4.3.2 and 4.7](https://www.etsi.org/deliver/etsi_ts/123500_123599/123527/18.06.00_60/ts_123527v180600p.pdf),
[BFD](https://www.rfc-editor.org/rfc/rfc5880.html), [VRRP](https://www.rfc-editor.org/rfc/rfc9568.html)
and the [Raft election and commitment rules](https://raft.github.io/raft.pdf).

### Qualification and stopping rules

Use a client on an independent node and a path that survives either worker.
Continuously exercise a real session modification through AMF, verify its
effect at the UPF, and sample numbered UE data packets separately. Log the
fault, first observed release/expiry, successful CAS, VIP, PFCP, SBI route,
and client completion on a correlated timeline. Include retries and timeouts.
Repeat process exit, active-only API partition and worker loss at randomized
points in the renewal cycle. Add paused process/host, asymmetric peer loss,
API latency under CPU load, lost update responses and delayed old requests.
Compare 1, 100 and 1,000 established sessions. Start with 10 runs per case;
use hundreds or more per qualifying condition, reporting sample size, p50,
p99, maximum, timeouts and confidence intervals before claiming tail latency.

The availability claim assumes a reachable Lease authority, MongoDB, UPF,
client path and a healthy backup. Record outages beyond those assumptions
separately. Reject a profile if an old active can change state, an operation
is applied twice, or normal peak load causes a false promotion. Include
Establishment for a new session and delayed Modification/Deletion for both
claimed and unclaimed sessions: per-session fencing only protects a session
once the UPF knows its generation. If stale effects are possible in that
window, require confirmed isolation or a set-wide epoch enforced atomically
at the UPF and equivalent checks at other write destinations before enabling
early promotion. A failed safety check disqualifies the timing result.
