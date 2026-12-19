import json
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable


EXPECTED_IMAGE_SCAN_NAMES = frozenset(
    {
        "Container image scan (product-amd64)",
        "Container image scan (product-arm64)",
        "Container image scan (product-armv7)",
        "Container image scan (docker-build-input)",
        "Container image scan (docker-build-optimized-input)",
        "Container image scan (cross-builder-input)",
        "Container image scan (m4b-test)",
        "Container image scan (node-fixture)",
        "Container image scan (x86-handoff-fixture)",
        "Container image scan (python-fixture)",
        "Container image scan (qbittorrent-fixture)",
        "Container image scan (musl-handoff-fixture)",
    }
)


def normalized_scan_name(name: str, conclusion: object) -> str | None:
    reusable_workflow_prefix = "security / "
    if name.startswith(reusable_workflow_prefix):
        name = name.removeprefix(reusable_workflow_prefix)
    if name == "Container image scan (${{ matrix.image }})" and conclusion == "skipped":
        return None
    if name.startswith("Container image scan ("):
        return name
    return None


def verify_image_scan_jobs(jobs: Iterable[dict[str, object]]) -> None:
    selected = []
    for job in jobs:
        name = job.get("name")
        if not isinstance(name, str):
            continue
        conclusion = job.get("conclusion")
        normalized = normalized_scan_name(name, conclusion)
        if normalized is not None:
            selected.append((normalized, conclusion))

    selected_names = [name for name, _ in selected]
    actual_names = set(selected_names)
    duplicates = sorted(name for name, count in Counter(selected_names).items() if count > 1)
    unsuccessful = sorted(
        (name, str(conclusion)) for name, conclusion in selected if conclusion != "success"
    )
    if (
        len(selected) != len(EXPECTED_IMAGE_SCAN_NAMES)
        or actual_names != EXPECTED_IMAGE_SCAN_NAMES
        or duplicates
        or unsuccessful
    ):
        missing = sorted(EXPECTED_IMAGE_SCAN_NAMES - actual_names)
        unexpected = sorted(actual_names - EXPECTED_IMAGE_SCAN_NAMES)
        raise ValueError(
            "expected exactly 12 successful base-controlled image scans"
            f"; missing={missing}; unexpected={unexpected}; "
            f"duplicates={duplicates}; non_successful={unsuccessful}"
        )


def wait_for_image_scan_jobs(
    fetch_jobs: Callable[[], Iterable[dict[str, object]]],
    *,
    attempts: int = 12,
    interval_seconds: float = 5,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    if interval_seconds < 0:
        raise ValueError("interval_seconds must not be negative")

    for attempt in range(attempts):
        try:
            verify_image_scan_jobs(fetch_jobs())
            return
        except ValueError as error:
            if attempt + 1 == attempts:
                raise ValueError(
                    f"GitHub Actions job listing did not converge after {attempts} snapshots: {error}"
                ) from error
            sleep(interval_seconds)


def fetch_github_action_jobs(repository: str, run_id: str) -> list[dict[str, object]]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("repository must be in owner/name form")
    if not run_id.isdecimal():
        raise ValueError("run_id must be numeric")

    try:
        response = subprocess.run(
            [
                "gh",
                "api",
                f"repos/{repository}/actions/runs/{run_id}/jobs?per_page=100",
                "--jq",
                "[.jobs[] | {name, conclusion}]",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() or f"gh api exited with status {error.returncode}"
        raise RuntimeError(f"could not read GitHub Actions job results: {detail}") from error
    jobs = json.loads(response.stdout)
    if not isinstance(jobs, list):
        raise ValueError("GitHub Actions returned a non-list job result")
    return jobs


def main() -> None:
    if len(sys.argv) != 5 or sys.argv[1] != "--run-id" or sys.argv[3] != "--repository":
        raise SystemExit(
            "usage: verify_security_image_scan_jobs.py --run-id <id> --repository <owner/name>"
        )
    try:
        wait_for_image_scan_jobs(
            lambda: fetch_github_action_jobs(sys.argv[4], sys.argv[2])
        )
    except (RuntimeError, ValueError) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
