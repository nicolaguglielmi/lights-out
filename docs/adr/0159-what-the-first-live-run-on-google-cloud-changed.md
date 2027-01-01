# ADR 0159 — What the first live run on Google Cloud changed

- Status: accepted (proposed on 2027-01-01 after the live run; the owner accepted it the same day)
- Date: 2027-01-01
- Milestone: M121
- Amends:
  - [ADR 0157](0157-the-gcp-delivery-as-documented.md): §7's Terraform (§3 here), and its list "What only a live run can say", answered in §8.
  - [ADR 0107](0107-cloud-registry-flags-and-proxy-slos.md) and [ADR 0128](0128-managed-l2-l3-cloud-adapters-and-live-conformance.md): what the registry adapters hand the container client and cosign, and for which platform they build (§1, §2).
  - [ADR 0026](0026-delivery-conformance-suite.md) §6, case 2: a second way to a healthy version (§5).
  - [ADR 0141](0141-sre-plugin-investigation-source.md): `./go investigate` is given the engine (§7).

## Context

On 2027-01-01 the Google Cloud delivery ran on a real project for the first time: a service from `plugins/cloud/gcp-cloud-deploy/infra`, a good version held at 25 % and promoted, a broken one rolled back at 5 % with no one asking, then the investigation and its post mortem. The sequence of ADR 0157 held. Getting there needed a workaround for each of these, and a person following the documentation would have stopped at the first:

1. The first `terraform apply` stops at the billing budget with a 403.
2. The push to Artifact Registry gets a 403. The adapters resolve a token for their own HTTP calls and give it to nobody else.
3. On an Apple computer the image is built for arm64. Cloud Run "specifically supports the Linux x86_64 ABI format".
4. An application that listens on a fixed port other than 8080 never starts.
5. `GET /healthz` gets Google's own 404: "To prevent conflicts with reserved paths, we recommend avoiding all paths that end in z".
6. The digest of the pushed image cannot be read where a name lookup is slow: 2.03 s for every lookup, measured in podman's containers on the owner's Mac, against a limit of 2 s for the whole connection.
7. `./go investigate` cannot start its harness: it never gets the engine's socket.
8. The post mortem is refused for `alert:0`, two times out of two. The role's prompt says that evidence is numbered from 1, and not that alerts are.
9. `./go delivery-conformance` cannot pass its second case: it turns the kill switch off in a local file, which a service on Cloud Run does not read.

The contract tests saw none of it. Each is the edge between lights-out and something the tests replace: a login, a CPU, a resolver, a reserved path.

## Decision

1. **The registry's token reaches the container client and cosign.** When `OCI_REGISTRY_USER` and a token are both known, `publish.sh` and `verify.sh` write a login for that one registry in a temporary directory, mode 600, and point `DOCKER_CONFIG` and `REGISTRY_AUTH_FILE` at it. It goes away with the script. A `DOCKER_CONFIG` the caller set is used as it is.
2. **Artifact Registry images are built for `linux/amd64`.** `OCI_PLATFORM` is passed to the build; `adapters/artifact-registry` sets `linux/amd64` when it is empty (provenance: Cloud Run's container contract). The generic `oci-registry` sets nothing.
3. **The Terraform applies with a person's login, and the port is the workload's.**
   - The budget, and only the budget, uses a second `google` provider with `user_project_override` and `billing_project`, as the resource's documentation requires of a user's credentials. Setting them for everything would make the project's own APIs answer for every call, before the same apply has enabled them.
   - `container_port`, default 8000: what `WORKLOAD_PORT` means when it is not set. Cloud Run also injects it as `PORT`.
4. **The health path is the workload's.** The delivery suite reads the version on the path of `WORKLOAD_HEALTH_PROBE`, as `ready.sh` already did; `/healthz` stays the default. On a 404 for a path that ends in `z`, `ready.sh` says that Cloud Run keeps those for itself.
5. **Case 2 can promote a version that is healthy by its name.** With `CONFORMANCE_GOOD_VERSION` set, case 2 releases that version and leaves the kill switch alone; the preflight refuses a version the kill switch names. The case still proves what it did: a healthy version is held at 25, then promoted to 100.
6. **A connection to a remote host may take 5 seconds, or the whole request's limit when that is shorter.** Provenance: the 2.03 s measured above, and the 5 s `resolv.conf(5)` gives one attempt by default. No request's own limit changes: PromQL queries and the load and smoke scripts keep their 3 s ([ADR 0044](0044-incident-in-postmortem-out.md) §8). Google's metrics endpoint answered in 2.2 to 2.5 s, lookup included. Calls to a metadata server stay short: it is next door or not there.
7. **`./go investigate` gets the engine's socket**, like every target that starts a container, and the ops-triage prompt says that `log`, `alert` and `evidence` are all numbered from 1.
8. **ADR 0157's open questions, answered** (an observer read the traffic every 9 s or so):

   | Question | Measured on 2027-01-01 |
   |---|---|
   | `canary-0` leaves the serving revision at 100 % | yes, 3 of 3 |
   | A rollout waiting for an advance can be cancelled at once | yes: `CANCELLED` within 17 s |
   | A phase keeps a Cloud Run tag it did not set | **no**: `stable` removed `previous`; `shift.sh` put it back 19 s later |
   | How long a phase takes | 30 to 60 s; creating a release and `canary-0`, 75 to 105 s |
   | How soon traffic moves back | within 7 s of the verdict |
   | The next canary after a rollback | starts at once |

   With these changes, and none of the workarounds, the same day: `GO: delivery-conformance`, six cases of six on Cloud Run in 23 minutes (stages of 240 s), and `./go investigate` and `./go postmortem` GO.

   `CLOUD_DEPLOY_PHASE_TIMEOUT` stays 900. It is a decision: the longest phase seen is under 2 minutes, and giving up early on a slow one costs more than waiting.

## Alternatives rejected

- **`docker login` in the adapter:** it writes the token in the user's own configuration and leaves it there. The workbench has no container CLI to run it with.
- **A route `/health` in the sample applications:** it changes what every level serves to suit one platform. The path was already a setting.
- **Setting the port in `deploy.sh`:** ADR 0157 §2 carries the service forward as it is.
- **Skipping case 2 on Cloud Run:** a suite that says GO without having promoted anything.
- **Longer limits everywhere:** the calls inside the plane answer in milliseconds or are refused.

## Consequences

- `uv sync` crashes (segmentation fault) when an amd64 image is built on an Apple computer under emulation. Not worked around here. The sample applications' images for Google Cloud are built on an amd64 machine; the guide says so.
- A service created by the earlier Terraform keeps its port: `ignore_changes` leaves the template alone. `gcloud run services update --port` changes it.
- A repository that already has its `.lights-out/load.sh` and `smoke.sh` keeps them, with 1 s to connect. Where a lookup takes 2 s no load arrives, and the release is refused for lack of traffic: change `--connect-timeout` in those two files.
