# Ansible

## Prerequisites: `ansible`

```bash
sudo apt update
sudo apt install -y software-properties-common
sudo add-apt-repository --yes --update ppa:ansible/ansible
sudo apt install -y ansible
```

## Deploy an active–standby SMF pair

The installer uses `ki225/free5gc-helm`. SSET is opt-in. It requires two
schedulable Kubernetes nodes on the same Multus N4 network, a Lease-capable
SMF image, an SSET-capable UPF image, and a MongoDB Secret in the `free5gc`
namespace with a `uri` key. Create the namespace and Secret on the target
cluster before installing the pair. Point the `[k8s]` inventory at the
deployment host of an already joined MicroK8s cluster.

Save the following as `sset-vars.yaml`. Replace the example image references
with your builds and reserve the two SMF N4 addresses on your network. Adjust
the Multus interfaces and addresses to match your cluster.

```yaml
free5gc_helm_values:
  global:
    userPlaneArchitecture: single
    smf:
      multus:
        enabled: true
        n4if:
          ipAddress: 10.100.50.244
      sset:
        enabled: true
        setId: smf-set.example.net
        image: registry.example.net/smf:sset
        backupN4Address: 10.100.50.245
        mongoSecretName: smf-mongo
    upf:
      multus:
        enabled: true
  free5gc-upf:
    upf:
      image:
        name: registry.example.net/upf
        tag: sset
```

From the repository root, run:

```bash
./quick-setup-helm.sh -e @sset-vars.yaml
```

The active SMF reports Ready through `/readyz`. The standby pod stays
Running and reports unready while it waits to take over.
## Single-VM SMF/N4 process validation

The updated SMF image and [process-recovery measurements](smf-process-ha.md)
cover established-session recovery on one VM. AMF/N2 and UPF remain unchanged.
