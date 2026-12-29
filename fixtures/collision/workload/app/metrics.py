"""The metrics page of ci/collision.sh's workload (docs/adr/0151)."""

REQUESTS = {"GET /": 3, "GET /metrics": 1}


def metrics_text():
    """The page, one line per counter."""
    return "".join(f'requests_total{{route="{r}"}} {n}\n' for r, n in sorted(REQUESTS.items()))
