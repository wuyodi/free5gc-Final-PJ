# SMF active–standby HA: architecture and failover timing

This note records how the active–standby SMF pair fails over today and how
long an unplanned failover takes in the two-worker kind lab. It compares the
SMF before and after eager session takeover.

## Components

| Component | Source | Role in failover |
|---|---|---|
| SMF | `ki225/smf` | Lease election, self-fencing, N4 VIP wait, PFCP association, session takeover |
| Helm chart | `ki225/free5gc-helm` | Active and standby Deployments on different nodes, Lease RBAC, selectorless SBI Service |
| UPF | `ki225/go-upf` | Accepts the shared SMF Set endpoint and keeps sessions while the SMF changes |
| HA controller | lab script (not packaged) | Confirms the old active stopped or fences its worker, assigns the N4 VIP, publishes the SBI EndpointSlice |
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

## Where the remaining time goes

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
- The UPF generation fencing IE was not enabled.
