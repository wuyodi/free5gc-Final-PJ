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

Median seconds to the first SBI 200, three runs each, from
`smf-ha-failover-timing.md`. Lease timers were still 5 s, 3 s and 500 ms.

| Build | Power-off | Partition | Process crash |
|---|---|---|---|
| Eager takeover (2026-12-10) | 4.41 | 9.84 | 10.00 |
| Generation fencing, controller assigns VIP and slice (2026-12-11) | 7.11 | 14.06 | 11.73 |
| Phase 2: pod-local VIP agent, SMF-written EndpointSlice (2026-12-11) | 2.92 | 6.00 | 0.97 |

- The eager and fencing rows were measured on different days and under
  different VM load, so their difference is not a cost of fencing.
- The phase 2 process-crash result meets the estimate of about 1 s.
- Partition and power-off are above the estimates because the estimates
  assumed the phase 1 Lease timers. A partition waits for the Lease, so
  shorter timers should cut it in proportion. Power-off waits about 2.3 s for
  the lab controller to confirm the stopped worker.
- Not yet done: the phase 1 timers, `minSyncPeriod: 0`, 10 or more runs per
  case, and a test that injects a write from a stale active.

Phase 1 is mostly configuration. Phase 2 removes the external controller from
the failover path. Phase 4 is worth evaluating only if phase 2 measurements
still miss the target. An API-only partition then no longer causes a
failover, because the active still has quorum.

## What to measure in each phase

- At least 10 runs per scenario, reported as p50 and p90.
- Also a run with hundreds of sessions, to size the eager pass and the hot
  standby.
- Faults closer to real failures: `docker pause` for a frozen host and
  `kill -STOP` for a hung process, in addition to `docker kill`.
- False failovers over a long run with 2 s Lease timers and added API server
  latency.
- Any PFCP request from a stale owner that the UPF accepts. The target count
  is zero.
