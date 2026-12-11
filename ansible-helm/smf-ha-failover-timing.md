# SMF active–standby HA: architecture and failover timing

This note records how the active–standby SMF pair fails over and how long an
unplanned failover takes in the two-worker kind lab. It compares four
builds: the SMF before and after eager session takeover, then with UPF
generation fencing, then with a pod-local agent that assigns the N4 VIP and
the SBI endpoint (phase 2 of the acceleration design).

## Components

| Component | Source | Role in failover |
|---|---|---|
| SMF | `ki225/smf` | Lease election, self-fencing, N4 VIP wait, PFCP association, session takeover |
| Helm chart | `ki225/free5gc-helm` | Active and standby Deployments on different nodes, Lease RBAC, selectorless SBI Service |
| UPF | `ki225/go-upf` | Accepts the shared SMF Set endpoint and keeps sessions while the SMF changes |
| HA controller | lab script (not packaged) | Confirms the old active stopped or fences its worker, assigns the N4 VIP, publishes the SBI EndpointSlice. With the phase 2 agent it only releases the Lease after a confirmed worker power-off |
| N4 VIP agent | `ki225/smf`, `cmd/n4agent` | Phase 2. A sidecar in each SMF pod. Installs the N4 VIP only inside the SMF's Lease term, sends gratuitous ARP, withdraws the VIP when the term ends, and releases the Lease when the SMF disconnects |
| MongoDB | single instance | SM context snapshots, owner, generation and operation for CAS, owner heartbeats |

```mermaid
flowchart TB
    AMF["AMF"] --> SBI["Fixed SBI Service<br/>10.96.50.50:8000"]
    SBI --> EP["EndpointSlice<br/>active member only"]
    EP --> A

    subgraph K8S["Kubernetes: two workers"]
        A["SMF A: active"]
        B["SMF B: standby"]
        L["Kubernetes Lease<br/>5s / 3s / 500ms"]
        A --- L
        B --- L
    end

    CTRL["HA controller<br/>polls every 250 ms"]
    L -. "new holder" .-> CTRL
    CTRL -. "fence old worker" .-> A
    CTRL -. "assign VIP + gratuitous ARP" .-> VIP
    CTRL -. "publish when Ready" .-> EP

    A --- VIP["N4 VIP<br/>10.116.200.32"]
    VIP <-->|"PFCP"| UPF["UPF<br/>keeps sessions"]
    A <--> DB["MongoDB<br/>snapshot, owner, generation"]
    B -. "supersede owners,<br/>eager takeover" .-> DB
```

## Failover sequence

```mermaid
sequenceDiagram
    autonumber
    participant B as SMF B (standby)
    participant K as Lease
    participant C as HA controller
    participant M as MongoDB
    participant U as UPF
    participant A as AMF

    Note over B,K: The active stops renewing.<br/>It self-fences at renewDeadline (3 s).
    B->>K: Acquire the Lease after it expires (5 s)<br/>or after the controller releases it
    C->>C: Confirm the old active stopped,<br/>or fence its worker
    C->>B: Assign the N4 VIP, send gratuitous ARP
    B->>M: Mark previous session owners superseded
    B->>U: PFCP Association Update
    par SBI
        B->>B: Start SBI, readiness passes
        C->>A: EndpointSlice points to B
    and Eager takeover
        loop every session of the SMF Set
            B->>M: CAS claim, generation + 1
            B->>U: PFCP Session Modification
        end
    end
```

A session that the eager pass cannot take over is still recovered on demand
when an AMF request or a UPF report arrives.

### What changed

| | Before (`main` at `2fd9b34`) | After (`feat/restore-sessions-on-promotion`) |
|---|---|---|
| When a previous owner stops blocking takeover | Its heartbeat is older than 8 s | Immediately after the new leader holds the N4 VIP, which the controller assigns only after fencing |
| What restores a session | An AMF request or a UPF report (every 10 s) | A background pass after the PFCP association, plus the on-demand path |
| Sessions with no traffic | Stay with the previous owner | Taken over by the background pass |
| Configuration | — | `pfcp.eagerTakeover.enabled` and `concurrency` (default off) |

Without a shared N4 VIP, the SMF does not supersede owners and keeps the 8 s
wait.

## Test method

- Lab: kind 1.33, two workers, compose free5GC core, one UE with one PDU
  session and a continuous ping.
- SMF images: `base` is `main` at `2fd9b34`. `eager` is the branch with
  `eagerTakeover.enabled: true`.
- Both images use Lease timers of 5 s, 3 s and 500 ms.
- Each scenario ran three times per image.
- Times are seconds from fault injection:
  - **Lease**: the standby holds the Lease.
  - **SBI**: first HTTP 200 from `/readyz` through `10.96.50.50`.
  - **Session**: MongoDB shows the session at a higher generation with no takeover in progress.

| Scenario | Fault |
|---|---|
| Worker power-off | `docker kill` of the active worker |
| API-only partition | Drop the active worker's traffic to the API server; it still reaches the UPF |
| Process crash | `crictl stop --timeout 0` of the active SMF container; the worker keeps running |

## Results

Median of three runs, with the range in brackets.

| Scenario | Image | Lease | SBI | Session |
|---|---|---|---|---|
| Worker power-off | base | 1.44 (1.41–1.52) | 4.39 (4.36–4.75) | 8.73 (8.44–8.98) |
| Worker power-off | eager | 1.45 (1.45–1.77) | 4.41 (4.02–5.84) | **2.86 (2.75–3.55)** |
| API-only partition | base | 5.52 (5.00–6.23) | 9.52 (9.36–10.38) | 13.19 (12.50–14.61) |
| API-only partition | eager | 5.50 (5.36–6.12) | 9.84 (9.34–10.34) | **10.45 (9.98–11.14)** |
| Process crash | base | 5.27 (4.62–5.62) | 9.89 (8.42–10.05) | 12.72 (8.30–14.16) |
| Process crash | eager | 5.36 (5.36–5.61) | 10.00 (9.30–10.06) | **7.75 (7.50–8.25)** |

- Eager takeover cut session recovery by about 5.9 s on worker power-off and
  about 5.0 s on process crash. The base session time also varied by up to
  6 s, because it depended on when the next UPF report arrived.
- Lease and SBI times did not change, as expected. Eager takeover does not
  touch detection, the VIP or the SBI endpoint.
- The partition scenario checks the session only after the SBI check passes,
  so its session time cannot be lower than its SBI time. The real takeover
  can be earlier.
- In one eager power-off run, the SMF logged the supersede, the association
  request and the completed pass within 112 ms. The pass restored one session
  in 12 ms.
- The UE ping lost no packets in any run, because the UPF keeps forwarding.

### All runs

| Image | Scenario | Run | Lease | SBI | Session |
|---|---|---|---|---|---|
| base | power-off | 1 | 1.41 | 4.75 | 8.44 |
| base | power-off | 2 | 1.44 | 4.36 | 8.73 |
| base | power-off | 3 | 1.52 | 4.39 | 8.98 |
| base | partition | 1 | 5.00 | 9.52 | 14.61 |
| base | partition | 2 | 5.52 | 9.36 | 13.19 |
| base | partition | 3 | 6.23 | 10.38 | 12.50 |
| base | process | 1 | 5.27 | 9.89 | 8.30 |
| base | process | 2 | 4.62 | 8.42 | 12.72 |
| base | process | 3 | 5.62 | 10.05 | 14.16 |
| eager | power-off | 1 | 1.45 | 4.02 | 2.75 |
| eager | power-off | 2 | 1.77 | 5.84 | 3.55 |
| eager | power-off | 3 | 1.45 | 4.41 | 2.86 |
| eager | partition | 1 | 5.36 | 9.84 | 10.45 |
| eager | partition | 2 | 5.50 | 9.34 | 9.98 |
| eager | partition | 3 | 6.12 | 10.34 | 11.14 |
| eager | process | 1 | 5.36 | 9.30 | 7.75 |
| eager | process | 2 | 5.61 | 10.00 | 7.50 |
| eager | process | 3 | 5.36 | 10.06 | 8.25 |

## Generation fencing and the pod-local VIP agent

Measured on 2026-12-11, after the eager runs above.

### What was added

- **Generation fencing.** Every PFCP session write after a takeover carries a
  vendor IE (enterprise 32473) with the ownership generation. The UPF
  rejects a write below the session's generation and echoes the generation
  it accepts. The SMF refuses a takeover that the UPF does not confirm.
  Both sides need `takeoverEnterpriseId`.
- **Behind a shared N4 VIP the takeover Modification has a CP F-SEID but no
  Node ID**, because every Set member uses the Set FQDN as its Node ID. The
  UPF therefore authorises a takeover on the CP F-SEID alone
  (`go-upf`, commit `2709b02`). The first fencing runs failed with "UPF did
  not confirm the PFCP takeover generation" until this was changed.
- **Pod-local VIP agent (phase 2).** The SMF reports each Lease term to the
  agent over a Unix socket. The agent installs the VIP inside the term and
  withdraws it when the term ends. If the SMF disconnects, the agent
  withdraws the VIP first and then releases the Lease with a
  compare-and-swap. The SMF also writes its own EndpointSlice for the
  selectorless SBI Service while it is the ready active member.

```mermaid
sequenceDiagram
    autonumber
    participant A as SMF A + agent (old active)
    participant K as Lease
    participant B as SMF B + agent (new active)
    participant U as UPF
    participant S as SBI Service

    A--xA: process stops
    A->>A: agent sees the disconnect, withdraws the VIP
    A->>K: agent releases the Lease (compare-and-swap)
    B->>K: acquires the Lease
    B->>B: agent installs the VIP, gratuitous ARP
    B->>U: PFCP Association Update, takeover with generation + 1
    U-->>B: echoes the generation
    B->>S: writes the EndpointSlice once ready
```

### Method

Same lab, faults and measurements as above, with these differences:

- Lease timers stay at 5 s, 3 s and 500 ms. Phase 1 timers were not applied.
- `fencing`: the eager image plus `takeoverEnterpriseId` on the SMFs and the
  UPF, with the lab controller still assigning the VIP and the slice.
- `phase2`: the agent runs in the `n4-tools` container, the SMF publishes its
  own EndpointSlice, and the controller runs in `--power-off-only` mode. It
  releases the Lease only when the holder's worker is not running.
- Three valid runs per case. Run numbers are not consecutive where a run
  failed and was repeated.

### Results

Median of three runs, with the range in brackets, in seconds from fault
injection.

| Scenario | Build | Lease | SBI | Session |
|---|---|---|---|---|
| Worker power-off | fencing | 2.22 (1.89–2.64) | 7.11 (7.00–9.49) | 5.41 (4.39–5.49) |
| Worker power-off | phase 2 | 2.33 (2.26–3.76) | **2.92 (2.83–3.98)** | **2.41 (2.41–4.16)** |
| API-only partition | fencing | 6.44 (5.94–6.53) | 14.06 (13.98–14.41) | 15.28 (14.80–15.45) |
| API-only partition | phase 2 | 6.05 (5.39–6.09) | **6.00 (5.34–6.50)** | **6.45 (5.33–6.53)** |
| Process crash | fencing | 5.59 (4.67–5.89) | 11.73 (10.83–12.66) | 9.36 (9.25–10.45) |
| Process crash | phase 2 | 1.03 (0.34–1.25) | **0.97 (0.66–1.17)** | **1.52 (1.11–1.73)** |

| Build | Scenario | Run | Lease | SBI | Session |
|---|---|---|---|---|---|
| fencing | power-off | 1 | 2.22 | 9.49 | 5.49 |
| fencing | power-off | 2 | 1.89 | 7.00 | 4.39 |
| fencing | power-off | 3 | 2.64 | 7.11 | 5.41 |
| fencing | partition | 2 | 5.94 | 13.98 | 14.80 |
| fencing | partition | 3 | 6.44 | 14.06 | 15.28 |
| fencing | partition | 4 | 6.53 | 14.41 | 15.45 |
| fencing | process | 1 | 5.59 | 11.73 | 9.36 |
| fencing | process | 2 | 5.89 | 12.66 | 10.45 |
| fencing | process | 3 | 4.67 | 10.83 | 9.25 |
| phase 2 | power-off | 1 | 3.76 | 3.98 | 4.16 |
| phase 2 | power-off | 2 | 2.33 | 2.92 | 2.41 |
| phase 2 | power-off | 3 | 2.26 | 2.83 | 2.41 |
| phase 2 | partition | 1 | 6.09 | 6.00 | 6.53 |
| phase 2 | partition | 2 | 6.05 | 6.50 | 6.45 |
| phase 2 | partition | 4 | 5.39 | 5.34 | 5.33 |
| phase 2 | process | 1 | 0.34 | 0.66 | 1.11 |
| phase 2 | process | 4 | 1.25 | 1.17 | 1.52 |
| phase 2 | process | 6 | 1.03 | 0.97 | 1.73 |

- Every takeover in both builds finished its eager pass with `failed=0` and
  no "did not confirm" message.
- Compared with `fencing` on the same day, phase 2 cut the time to the first
  SBI 200 by about 4 s on power-off, 8 s on partition and 10.8 s on process
  crash. It removes the controller from the path of the VIP and the
  EndpointSlice.
- A process crash no longer waits for the Lease to expire. The agent
  releases it as soon as the SMF disconnects, so detection takes about
  1 s.
- On a partition, the standby still waits for the Lease to expire, so the
  time stays close to the Lease duration of about 6 s. The old active
  self-fences at the renew deadline and its agent withdraws the VIP when the
  term ends. Shorter Lease timers are the lever here.
- On power-off, the controller still has to detect the stopped worker
  (about 2.3 s). After that, the VIP and the endpoint are ready in about
  0.6 s.
- The `fencing` build was slower than the `eager` build measured on
  2026-12-10 (for example, power-off SBI 7.11 s against 4.41 s). The eager
  build was not repeated on the same day, so this note does not attribute
  the difference to fencing. The controller path was slower on the loaded VM
  (VIP assignment took 2.4 s after the Lease change in one run).
- The UPF rejecting stale generations is covered by the go-upf unit test
  `TestSharedVIPTakeoverFencesThePreviousActive`. These lab runs did not
  inject a write from a stale active.

### Runs that did not count

- fencing partition 1: the test's own Docker call exceeded 5 s. It was
  repeated as run 4.
- phase 2 process 2: `crictl stop` hit a runtime deadline, which is VM load.
  The case was repeated as runs 4 and 6.
- The phase 2 matrix stopped twice while waiting for the steady state after
  the pods had restarted. Both times the SMF had self-fenced because Lease
  renewals timed out against the API server under load. This is the
  intended behaviour, but it limits how many runs can be chained.

## Stale writes, ten-run percentiles and the phase 1 timers

Measured on 2026-12-11 with the tools in `shared-vip-validation/eval-20261212/`
(README there). The lab SMF image contains the Lease request timeout change
below, and the lab UPF logs every generation decision.

### Changes made for these runs

- **Lab etcd, `--unsafe-no-fsync=true`.** Set in the kind control-plane's etcd
  static pod manifest (original saved as `/root/etcd.yaml.orig` in that
  container). Only for this lab: it gives up durability. The reason was a
  Docker Desktop disk with etcd "took too long" warnings of up to about
  820 ms, which made Lease renewals time out and the SMFs fence themselves
  about 50 times in 2 h while idle.
- **SMF Lease request timeout** (`pkg/service/set_leadership.go`, commit
  `92ccea5` on `feat/assign-n4-vip-in-pod`). One Lease request used to time out
  after `retryPeriod` (500 ms). It now times out after `renewDeadline / 2`
  (1.5 s with the 5 s / 3 s / 500 ms timers). That is still below
  `renewDeadline`, so the instant at which a partitioned active fences itself
  is unchanged; only a slow request is no longer counted as a failure. A unit
  test checks the value against three timer sets.
- **UPF logging** (go-upf, commits `57895ee` and `6282e0c` on
  `feat/enforce-generation-fencing-shared-vip`). WARN for every request
  rejected by the generation check (UP and CP SEID, request and current
  generation, UDP source), INFO for every accepted generation increase. The
  unit test asserts both.

### Effect of the etcd setting

Ten-minute windows with the SMFs idle, the old SMF image and Lease timers
5 s / 3 s / 500 ms:

| Window | etcd "took too long" | Lease holder changes | SMF container restarts |
|---|---|---|---|
| Before (11:05-11:15 UTC) | 166 | 4 | 3 |
| After (11:26-11:36 UTC) | 140 (133 are slow read-only ranges, median 299 ms, max 772 ms) | 0 | 0 |

- The number of warnings did not fall in a meaningful way, and the remaining
  ones are slow reads, not slow writes. So fsync was not the whole cause of
  the stalls. The drop from 4 holder changes to 0 is from one window each and
  cannot be attributed to the etcd flag: the same cluster logged 0 warnings
  in the 10 minutes before 11:05 and 360-840 per 10 minutes between 09:30 and
  10:40, when other work ran on the VM. Host load is a confounder.
- Later idle windows after the SMF change still had 182 and 202 warnings.

### Stale-write test

`stale-write` is a small Go CLI (go-pfcp, same version as go-upf). It sends one
PFCP Session Modification Request with a CP F-SEID, optionally a Node ID and
optionally the private IE 0x8001 (enterprise 32473; one version byte `1`, then
the generation as a big-endian uint64), the same harmless takeover message that
the SMF sends. `stale_write_eval.py` records the generation N and SEIDs, takes
the active down, waits for a higher generation, and then sends from inside
the pods' network namespaces (`nsenter` on the worker):

- **a**: from the new active (holds the VIP, valid association), generation N
  with a CP F-SEID.
- **b**: same path, no generation IE.
- **c**: from the old pod with its own N4 address, generation N.
- **d**: from the new active with the current generation (positive control).
- **e** (SIGSTOP variant only): from the old pod after SIGCONT, generation N.

Two variants: process crash of the active (`crictl stop`), and SIGSTOP of the
active SMF for 20 s followed by SIGCONT. 3 and 9 repetitions.

| Case | Path | Generation sent | Cause returned | Accepted | Rejected by | n |
|---|---|---|---|---|---|---|
| a | new active, VIP | N | 64 Request rejected | 0 | generation check (WARN logged each time) | 12 |
| b | new active, VIP | none | 64 Request rejected | 0 | generation check (WARN logged each time) | 12 |
| c | old pod, own address | N | 72 No established PFCP association | 0 | association check, no WARN | 12 |
| e | old pod after SIGCONT | N | 72 No established PFCP association | 0 | association check, no WARN | 9 |
| d (control) | new active, VIP | current | 1 Request accepted, generation echoed | 12 of 12 | n/a | 12 |

- **Stale writes sent: 45. Accepted: 0.** An earlier pass of 7 stale writes
  with the UPF build before the source-address fix also had 0 accepted
  (`stale-results-prelim-run1.tsv`).
- The UE ping passed after every one of the 12 runs.
- The old SMF's own address is stopped by the association check, so this
  test does not show what the generation check alone would do for that path.
  Case a covers that: the sender is a valid association member and only the
  generation stops it.
- In the SIGSTOP variant the old pod had already lost the VIP when the
  tests ran, so the case "old pod still holds the VIP" never occurred and was
  not tested.
- After SIGCONT, the evidence that the old SMF self-fenced differs by run. Runs 4, 5, 7, 8 and 9: the container's
  terminated state shows exit code 0 after the resume (the SMF exits cleanly
  when it loses the Lease). Run 6: the detector found nothing in its window,
  and the pod state read by hand afterwards showed exit code 0 at the second
  of the resume. Runs 1 and 2 were judged by a first detector that saw a
  restart but did not record the exit code. Run 3 had no evidence within
  that detector's window and was not checked afterwards. So 6 of 9 runs have
  an exit code 0 record, 2 show a restart, and 1 has no evidence. The ten-run
  pause and sigstop sets below used the final detector.
- No stale write was produced by the old SMF itself: in all SIGSTOP runs the
  UPF logged no rejection other than the ones this test sent.
- The "forwarding unchanged" check is the UE ping and the accepted/rejected
  Cause. It did not read the UPF's rules back.

### Phase 1 timers: not usable on this lab

`setup_phase1.py` set Lease 2 s / 1.5 s / 300 ms (valid under the SMF's
`pfcp.activeSetTimers` rules) on both SMF ConfigMaps and
`iptables.minSyncPeriod: 0s` in the kube-proxy ConfigMap, and restarted
kube-proxy and the SMFs. The 5 s / 3 s / 500 ms ConfigMaps and the kube-proxy
`1s` setting were restored with `--revert` from JSON backups.

| Idle window | Lease holder changes | SMF restarts | etcd "took too long" |
|---|---|---|---|
| 12:04-12:14 UTC | 1 | 1 | 182 |
| 12:14-12:24 UTC | 2 | 2 | 202 |

Three false failovers in 20 idle minutes. In the log of the first SMF that
fenced itself, a Lease update failed at 12:10:28.677, a Lease read with
`timeout=750ms` (half of the 1.5 s renew deadline) failed 0.6 s later, and
klog printed "Failed to renew lease". The API server on this host stalls for
longer than a 1.5 s renew deadline allows. The klog lines are in
`phase1-idle-evidence-leaderelection.log`.
No fault-injection matrix was run with these timers. The matrix and soak below
use 5 s / 3 s / 500 ms instead, under the tag `phase2-10x`.

### Ten runs per fault (5 s / 3 s / 500 ms, phase 2 build)

`ha_eval.py --tag phase2-10x --runs 10`. Seconds from fault injection; n = 10
valid runs per fault; p50 and p90 are nearest-rank values. Faults: `crash` is
`docker kill` of the active worker, `partition` drops the active worker's API
traffic, `process` is `crictl stop` of the smf container, `pause` is
`docker pause` of the active worker for 20 s, `sigstop` is SIGSTOP of the smf
process for 20 s.

| Fault | Lease p50 / p90 | First SBI 200 p50 / p90 (min-max) | Session takeover p50 / p90 |
|---|---|---|---|
| crash | 1.28 / 1.89 | 1.72 / 2.25 (1.62-2.92) | 1.78 / 2.36 |
| partition | 5.61 / 6.12 | 5.62 / 6.17 (4.62-6.39) | 5.61 / 6.66 |
| process | 0.91 / 1.02 | 0.94 / 1.23 (0.66-1.25) | 1.41 / 1.52 |
| pause (20 s) | 5.09 / 5.61 | 5.30 / 6.47 (5.08-7.08) | 5.52 / 6.27 |
| sigstop (20 s) | 5.51 / 5.76 | 6.22 / 6.36 (5.42-6.45) | 5.78 / 5.95 |

- After `pause` and after `sigstop`, the old active self-fenced on resume in
  10 of 10 runs each (exit code 0 shortly after the resume). The UPF logged
  no generation rejection in those windows, so the old SMF did not send a
  stale write. Each run had one INFO line for the new active's own
  generation increase (10 of 10).
- The earlier three-run phase 2 median for crash was 2.92 s to the first SBI
  200; this run set gives 1.72 s. The earlier runs were on a loaded VM; load
  was not measured for this run set, so the difference is not attributed to a
  code change.
- The 20 s pause and stop are longer than the Lease, so the standby takes over
  at about the Lease duration, like the partition.

### Runs that did not count (this section)

- `process` run 1 failed: the harness never saw the SBI fail, so it could not
  time the recovery. It was repeated as run 11 (10 valid runs).
- Pods were in CrashLoopBackOff at the end of the matrix. A first soak start
  hit that, was stopped by hand and restarted once the pods were steady.
- A 1 hour soak with 100 ms added to the control plane's network was started
  and stopped after one minute: at 14:27 UTC something other than these tests
  changed both SMF Deployments to the image `smf-shared-vip:lease-watch-trial`
  and restarted both workers (a `watch-failover-eval` directory appeared in
  the lab folder at the same time; it was not identified further and left
  alone). The delay soak was not rerun, since it would have run on a
  different SMF image and next to that job. The stale-write, matrix and 1 hour soak finished before that change.
  Rows from the aborted soak are kept in `aborted-soak-delay100.*` and are
  not results.

### Soak (no faults, 5 s / 3 s / 500 ms, phase 2 build)

`soak.py --hours 1 --tag phase2-10x`, one probe per second through the
ClusterIP and 58 UE pings per minute:

| Window | Lease holder changes | SMF restarts | Self-fence log lines | SBI probe failures | UE ping loss |
|---|---|---|---|---|---|
| 1 h, no delay | 0 | 0 | 0 | 0 of 3600 | 0 of 3480 |
| 1 h, +100 ms on the control plane | not completed (see above) | | | | |

## Where the remaining time goes

These costs describe the `eager` build.

| Scenario | Dominant cost |
|---|---|
| Worker power-off | The controller detects the stopped worker and releases the Lease (about 1.5 s). VIP assignment, readiness and EndpointSlice publication take about 3 s more. |
| API-only partition | The standby waits for the Lease to expire (about 5 s), then the controller fences the old worker and assigns the VIP. |
| Process crash | The Lease is not released when the process dies, so the standby waits for it to expire (about 5 s). The controller then fences the whole worker. |

## Limits of these results

- One session in all runs, so nothing is known about hundreds of sessions.
  The first three sections have three runs per case; the ten-run section has
  ten and reports p50 and p90, which for ten runs are the 5th and 9th
  smallest values.
- `docker kill` of a kind node is not a real power loss. TCP peers see
  resets that a dead host would not send.
- The controller is a lab script that uses Docker to confirm and fence
  nodes. Real nodes need a power-off or fencing API.
- The compose AMF reaches the SBI ClusterIP through one fixed kind node.
  For each run, the AMF route pointed at the standby's worker, so that
  fencing the active worker did not cut the AMF's only path.
- Restarting a fenced kind worker with a plain `docker start` can swap its
  kind and N4 interfaces. Between runs, the test restarted such a worker
  with the N4 network attached last.
- The stale-write test covers sends from inside the pods' network
  namespaces by a test tool, 45 stale writes in 12 takeovers. It did not read
  the UPF rules back, did not include a stale SMF holding the VIP, and the
  old pod's own address is stopped by the association check before the
  generation is looked at.
- The lab etcd runs with `--unsafe-no-fsync=true`; a real cluster should not.
  The reduction in false failovers cannot be attributed to it (see the etcd
  windows above).
- Fault runs use `docker pause` and SIGSTOP of 20 s only; other pause lengths
  were not tried. Both exceed the Lease duration, so they act like a
  partition for the standby.
- The UPF generation fencing IE was not enabled in the `base` and `eager`
  runs. It was enabled in the `fencing` and `phase 2` runs.
- The phase 2 numbers keep the 5 s, 3 s and 500 ms Lease timers. The 2 s,
  1.5 s and 300 ms timers produced false failovers while idle on this lab
  and were not measured under faults, so nothing is known about their
  failover times. Whether they work on a quieter host is open.
- The `fencing` and `phase 2` runs were on a VM that also ran another kind
  cluster (load average about 20). Several Lease renewals timed out against
  the API server.
- With the phase 2 controller, a stopped worker is still detected by a lab
  script that uses Docker. Real nodes need a power-off or fencing API.
