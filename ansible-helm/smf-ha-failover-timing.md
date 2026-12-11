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

## Where the remaining time goes

These costs describe the `eager` build.

| Scenario | Dominant cost |
|---|---|
| Worker power-off | The controller detects the stopped worker and releases the Lease (about 1.5 s). VIP assignment, readiness and EndpointSlice publication take about 3 s more. |
| API-only partition | The standby waits for the Lease to expire (about 5 s), then the controller fences the old worker and assigns the VIP. |
| Process crash | The Lease is not released when the process dies, so the standby waits for it to expire (about 5 s). The controller then fences the whole worker. |

## Limits of these results

- Three runs per case and one session. These numbers are not percentiles
  and say nothing about large session counts.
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
- The UPF generation fencing IE was not enabled in the `base` and `eager`
  runs. It was enabled in the `fencing` and `phase 2` runs.
- The phase 2 numbers keep the 5 s, 3 s and 500 ms Lease timers. They say
  nothing about shorter timers.
- The `fencing` and `phase 2` runs were on a VM that also ran another kind
  cluster (load average about 20). Several Lease renewals timed out against
  the API server.
- With the phase 2 controller, a stopped worker is still detected by a lab
  script that uses Docker. Real nodes need a power-off or fencing API.
