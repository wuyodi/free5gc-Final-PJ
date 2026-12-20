# N4 path failover in the single-node Helm lab

This opt-in experiment keeps the current SMF and UPF owners, their UDP
sockets and the PFCP peer addresses across a path change. Build the SMF, route agent and UPF from the pinned NF submodules.
The SMF changes extend [wuyodi/smf#3](https://github.com/wuyodi/smf/pull/3).
The regular deployment keeps its existing network layout.

| Interface | Network | SMF | UPF | Purpose |
| --- | --- | --- | --- | --- |
| net1 | ha-core | 10.204.0.2 | 10.204.0.8 | Existing SBI and N3/N6 connectivity |
| net2 | ha-n4-a | 10.202.0.2 | 10.202.0.8 | Initial N4 path A |
| net3 | ha-n4-b | 10.203.0.2 | 10.203.0.8 | Alternate N4 path B |
| lo | /32 | 10.206.0.2 | 10.206.0.8 | Fixed PFCP endpoints, UDP 8805 |

Multus attaches both paths when each Pod starts. Each bridge has a fixed
host-local lease per endpoint. A native sidecar in each Pod owns the route
to the opposite /32. The SMF reaches both agents over a private, node-local
Unix socket directory. The sidecars need `iproute2`, `ping`, `NET_ADMIN`
and `NET_RAW`. The staged UE runtime image provides the tools. An unreachable
covering route prevents fallback to eth0 when a link loses its /32 route.

The two-second grace period includes the initial Heartbeat transaction and
retries. The SMF probes the standby in parallel. If grace expires and the
standby responds, the SMF changes the return route first, changes its own
route, then checks a PFCP Heartbeat and the peer recovery timestamp. It stays
on the working path when the former link returns. When neither path
works, the SMF retains the association and blocks new
session work until a matching heartbeat returns. A newer peer recovery
timestamp triggers restart handling. No additional Pod or interface is
created on failover.

The N4 lab replaces the fixture's 1,000-byte threshold and 10-second
period with the core defaults of 500,000 bytes and 30 seconds. Other
configured values are preserved. This reduces report generation
at a given user traffic rate. It does not raise the processing capacity of
the charging backend. Offline usage can stay unreported for longer.

The UPF targets gtp5g 0.9.5. With volume thresholds or quotas, it uses
one kernel counter bucket and keeps periodic reporting in the UPF timer.
This prevents repeated volume reports while a previous bucket is reset.
Using an older UPF binary with the higher threshold still risks a report
storm once traffic reaches that threshold.

For whole-second periods of at least five seconds, the UPF spreads
periodic reports across one-second slots by SEID. All URRs for the same
session and period stay together. The first interval can be shorter
than a full period. Sessions that map to the same slot still report
together, so this does not impose a hard rate limit.

The N4 overlay also sets UPF `pfcp.usageReportWindow: 8` unless configured.
Zero or omission in the UPF config disables pacing. When the UPF has at
least this many outbound transactions, it queues new usage requests in
memory. It starts their retransmission timers on send. The PFCP loop
continues processing inbound messages and timeouts. At 128 waiting
requests it stops draining the report input channel until space opens.
This can delay paging and charging. Downlink data notifications themselves
are not rate limited. The queue is volatile and drops stale reports for
replaced sessions. Check the time from usage measurement to the last
response as well as the per-request RTT.

## Fresh deployment

Use a clean checkout of this branch and the [HA lab prerequisites](../person4/README.md).
The full run needs the pinned images, Go 1.26.2, gtp5g 0.9.5, TUN and a
disposable Linux VM. The project uses kind with Kubernetes 1.35. Native
sidecars must be available (Kubernetes 1.29 or newer). Only the colocated
active/backup UPF pair and one UPF are covered.

```bash
git submodule update --init --recursive
python3 ha/person4/lab.py fresh --variant ha --n4-path-ha --output /tmp/p4-results/n4-deploy
python3 ha/k8s/n4_path_check.py --kubeconfig ha/k8s/runtime/kubeconfig --inject --check-ue
```

The fresh runner passes `--n4-path-ha` to `prepare.py`. It stages both NF
configs, builds the agent from the pinned SMF checkout and records its hash.
`deploy.py` installs scoped NAT exceptions in the disposable kind node
before starting the NFs. These preserve the two PFCP addresses and the
SMF's ICMP probes across kind masquerading. They remain until the node is
removed. Use the runner for a new lab. A Helm flag alone cannot stage files
or install those node rules. Changing PFCP identities on a running release
is outside this procedure.

## Verification

Run the fault test only against an isolated lab. It starts on net2, probes
the standby and takes the active SMF link down for six seconds. An in-Pod
shell trap brings the link back up. The test checks both routes, grace expiry,
a successful Heartbeat, no additional association setup and unchanged Pod
and container identities. It repeats with net3 down and finishes on net2.
With `--check-ue` it also compares the single settled session's identity and
PFCP context and checks UE tunnel pings before and after each fault.
Those samples cannot establish continuous zero packet loss.

For a PFCP-only fixture omit `--check-ue`. The older `n4_partition.py`
targets the original net1 addresses and exercises a different recovery case.
Both N4 bridges share a node, kernel and Pod network namespaces. This test
does not cover loss of the node, cross-node fencing or simultaneous loss of
both paths.

### Control-plane validation on this branch

Helm 4.3.3 rendered 17 StatefulSets. The Kubernetes 1.35 API accepted
the full manifest in a server-side dry run. Only the SMF and UPF were
started for the live test, using local free5GC runtime images with Multus
4.3.2. The lab's pinned runtime image set was unavailable. The SMF was
built from `2d0f186`. A test entry point ran the pinned go-upf PFCP server
with `forwarder.Empty{}` because the WSL kernel lacked gtp5g. The test did
not deploy the NRF or exercise UE sessions or forwarding rules.

| Fault | Observed result |
| --- | --- |
| Drop SMF-to-UPF UDP 8805 for 0.8 seconds | Heartbeats resumed on net2 without reassociation |
| Disable net2 for six seconds | After grace, both routes used net3 and PFCP responded |
| Restore net2, then disable net3 for six seconds | Both routes returned to net2 and PFCP responded |

Across two rounds of bidirectional failover, both Pods and all containers
kept their identities. The SMF logged only the
initial Association Setup. Applying the node setup twice left four scoped
NAT exceptions.

Run the offline tests with Python 3, PyYAML and Helm on PATH or in
`ha/k8s/tools`.

```bash
python3 -m unittest discover -s ha/k8s -p test_n4_paths.py
```
