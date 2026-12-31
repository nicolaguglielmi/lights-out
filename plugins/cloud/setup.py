#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Stage Terraform + OIDC starter files for a cloud Delivery plugin."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

PLUGINS_DIR = Path(__file__).resolve().parent

PROVIDERS: dict[str, tuple[str, ...]] = {
    "gcp-cloud-deploy": ("gcloud", "terraform", "jq", "curl"),
    "aws-ecs-codedeploy": ("aws", "terraform", "jq", "curl"),
    "azure-container-apps": ("az", "terraform", "jq", "curl"),
    "hetzner-k3s": ("kubectl", "hcloud", "terraform", "jq", "curl"),
}

SLO_MODES = ("proxy", "otel")


def _stage_templates(plugin_dir: Path, target_dir: Path) -> None:
    """Copy infra/ and ci/ templates from the plugin directory into target_dir."""
    target_dir.mkdir(parents=True, exist_ok=True)
    for sub in ("infra", "ci"):
        src = plugin_dir / sub
        if not src.is_dir():
            raise FileNotFoundError(f"missing template directory: {src}")
        shutil.copytree(src, target_dir / sub, dirs_exist_ok=True)


def _check_clis(clis: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """Return (present, missing) tool lists found on PATH."""
    present: list[str] = []
    missing: list[str] = []
    for tool in clis:
        if shutil.which(tool):
            present.append(tool)
        else:
            missing.append(tool)
    return present, missing


def main(argv: list[str] | None = None) -> int:
    """Validate CLOUD and SLO_MODE, inspect CLI availability, stage infra/ci templates, and report."""
    parser = argparse.ArgumentParser(description="Stage a cloud Delivery plugin starter.")
    parser.add_argument("--cloud", default=os.environ.get("CLOUD", ""), help="Cloud plugin name")
    parser.add_argument(
        "--out",
        default=os.environ.get("CLOUD_SETUP_DIR", ".crew/cloud"),
        help="Output parent directory (default: .crew/cloud)",
    )
    parser.add_argument(
        "--slo-mode",
        default=os.environ.get("SLO_MODE", "proxy"),
        help="SLO query mode: proxy (default, slo-ingress.promql) or otel (slo.promql)",
    )
    args = parser.parse_args(argv)

    cloud = (args.cloud or "").strip()
    valid = ", ".join(PROVIDERS)
    if not cloud:
        print(f"NO-GO: cloud-setup — CLOUD is required; pass CLOUD=<provider> ({valid})")
        return 1
    if cloud not in PROVIDERS:
        print(f"NO-GO: cloud-setup — unknown CLOUD={cloud!r}; expected one of: {valid}")
        return 1

    slo_mode = (args.slo_mode or "").strip()
    if slo_mode not in SLO_MODES:
        print(f"NO-GO: cloud-setup — invalid SLO_MODE={slo_mode!r}; expected one of: {', '.join(SLO_MODES)}")
        return 1

    plugin_dir = PLUGINS_DIR / cloud
    slo_file = plugin_dir / ("slo-ingress.promql" if slo_mode == "proxy" else "slo.promql")
    target_dir = Path(args.out) / cloud
    try:
        _stage_templates(plugin_dir, target_dir)
    except OSError as exc:
        print(f"NO-GO: cloud-setup — failed to stage {cloud}: {exc}")
        return 1

    present, missing = _check_clis(PROVIDERS[cloud])
    print(f"[cloud-setup] provider={cloud} slo_mode={slo_mode} slo_promql={slo_file} staged={target_dir}", file=sys.stderr)
    print(
        f"[cloud-setup] CLIs present: {', '.join(present) if present else 'none'}; "
        f"missing: {', '.join(missing) if missing else 'none'}",
        file=sys.stderr,
    )
    print("[cloud-setup] next steps (review Terraform + OIDC starter; never commit static keys):", file=sys.stderr)
    print(f"  1. Review {target_dir}/infra/main.tf, variables.tf, outputs.tf and apply with Terraform", file=sys.stderr)
    print(f"  2. Wire keyless OIDC workflow from {target_dir}/ci/github-oidc.yml or gitlab-oidc.yml", file=sys.stderr)
    if (plugin_dir / "slo-promql.sh").is_file() and slo_mode == "proxy":
        print(f"  3. Export ADAPTERS_PATH={PLUGINS_DIR}, WORKBENCH_FLAVOUR=cloud and provider env vars; pass", file=sys.stderr)
        print("     METRICS=managed-prometheus STAGE_SECONDS=300 to ./go: the queries read the platform's own", file=sys.stderr)
        print("     request metrics. Set SLO_PROMQL only when an Envoy of yours fronts the service", file=sys.stderr)
        print(f"     ({slo_file}),", file=sys.stderr)
    else:
        print(f"  3. Export ADAPTERS_PATH={PLUGINS_DIR}, SLO_PROMQL={slo_file}, and provider env vars,", file=sys.stderr)
    print("     plus remote Registry/Flags bridge:", file=sys.stderr)
    print("       REGISTRY=oci-registry OCI_REGISTRY_REPO=<registry>/<repo>", file=sys.stderr)
    print("       FLAGS=flags-file  (or FLAGS=flags-http FLAGS_URL=<ofrep-url>)", file=sys.stderr)
    print("  4. Verify conformance against your cloud account:", file=sys.stderr)
    print(f"     ./go delivery-conformance DELIVERY=outside/{cloud} ADAPTERS_PATH={PLUGINS_DIR}", file=sys.stderr)

    print(
        f"GO: cloud-setup — {cloud} ({slo_mode} SLO) staged in {target_dir}; "
        f"run ./go delivery-conformance DELIVERY=outside/{cloud} ADAPTERS_PATH={PLUGINS_DIR}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
