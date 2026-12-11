# SMF active-backup deployment integration draft

This opt-in deployment pairs the `wuyodi/smf` and `wuyodi/go-upf` integration
Drafts. Their exact submodule commits are the source lock; the chart is pinned
to `ki225/free5gc-helm` at `610ac2d966b718b5cabb024f06a003b5ae0f76fa`.
The ordinary installer continues using its existing chart pin when HA
integration is disabled. AMF, NRF and the other NF pins are unchanged.

## Build and review

After checking out this branch:

```sh
git submodule sync -- NFs/smf NFs/upf
git submodule update --init NFs/smf NFs/upf
docker build -f ansible-helm/Dockerfile.smf-ha -t REGISTRY/smf:HA_SHA NFs/smf
docker build -f ansible-helm/Dockerfile.upf-ha -t REGISTRY/upf:HA_SHA NFs/upf
```

Publish the reviewed images separately and replace the image references in a
copy of `smf-ha-vars.example.yaml`. No images are published by this Draft.
The SMF SSET image accepts a complete digest reference. The pinned UPF chart
renders `name:tag`; use a registry-enforced immutable tag and record its resolved
digest in the deployment acceptance evidence.

The chart predates eager takeover and per-write generation configuration.
`smf-ha-post-render.py` fills only those missing settings in the two SMF
ConfigMaps and one UPF ConfigMap. It checks matching Set/VIP authorization and
rejects overlapping SMF and reserved UPF address pools. It leaves the pinned
chart checkout intact. Keep the same post-renderer for every HA upgrade.

## Required deployment dependency

The external HA controller is **not packaged by these Drafts**. Before setting
`smf_ha_external_controller_ready: true`, verify that the deployment has a
controller which:

1. Confirms the previous active stopped, or fences it using the deployment's
   actual node/process control mechanism.
2. Assigns the N4 VIP only after that proof and announces the new owner.
3. Publishes only the VIP-owning, ready active SMF in the selectorless SBI
   Service's EndpointSlice, and withdraws obsolete endpoints.

The example grants NET_ADMIN/NET_RAW for controllers using `kubectl exec` to
assign the VIP and run `arping`; adjust this to the actual controller design.
The existing Kubernetes Lease roles and MongoDB Secret are also required.
The Secret must exist in `free5gc` with a `uri` key. Use the dedicated database
shown in the example: this SMF backport uses snapshot schema 2 and rejects
other snapshot schemas without deleting them.

Use two schedulable nodes on the same Multus N4 network. Adapt the interfaces,
addresses, registry references, shared NRF UUID and MongoDB settings. The
example reserves `10.60.128.0/17` exclusively for the UPF profile while SMF
allocates from `10.60.0.0/17`. The example private-IE enterprise ID is for the
lab; use an assigned non-3GPP enterprise ID outside it.

Then use the existing installer with your adapted vars:

```sh
./quick-setup-helm.sh -e @my-smf-ha-vars.yaml
```

## Acceptance before merge

- Review the component Drafts and build/publish their final images.
- Package and verify the external controller for the intended environment.
- Ensure AMF can reach the SBI Service after either worker fails; a route
  through one fixed worker is insufficient.
- Exercise process exit/freeze, worker failure, API partition and return of
  the old active. Confirm one VIP owner and one SBI endpoint.
- With an existing UE, retain the original smContextRef, UE IP and UP F-SEID;
  complete Update, Release and Session Report handling; reject every stale
  ownership-generation write.
- Repeat with multiple sessions and report recovery time and packet loss.

The single-VM/N2-relay Draft, EES, charging journals, URR timer research,
shorter Lease proposal, hot standby and MongoDB replication are excluded.
These Drafts do not provide UPF or database HA and have not passed the final
combined real-kernel/UE fault test.
