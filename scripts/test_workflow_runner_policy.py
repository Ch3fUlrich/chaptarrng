import hashlib
import os
import re
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from verify_security_image_scan_jobs import (
    EXPECTED_IMAGE_SCAN_NAMES,
    verify_image_scan_jobs,
    wait_for_image_scan_jobs,
)


WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "build.yml"


def event_block(source: str, event: str) -> str:
    lines = source.splitlines()
    start = lines.index(f"  {event}:")
    body = []
    for line in lines[start + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) <= 2:
            break
        body.append(line)
    return "\n".join(body)


def job_block(source: str, job: str) -> str:
    lines = source.splitlines()
    start = lines.index(f"  {job}:")
    body = []
    for line in lines[start + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) <= 2:
            break
        body.append(line)
    return "\n".join(body)


def step_block(source: str, name: str) -> str:
    lines = source.splitlines()
    marker = f"    - name: {name}"
    start = lines.index(marker)
    body = []
    for line in lines[start + 1 :]:
        if line.startswith("    - name:"):
            break
        body.append(line)
    return "\n".join(body)


def choice_options(input_body: str) -> set[str]:
    inline = re.search(r"(?m)^\s*options:\s*\[([^\]]*)\]\s*$", input_body)
    if inline:
        values = inline.group(1).split(",")
    else:
        values = re.findall(r"(?m)^\s*-\s*([^\s#]+)\s*$", input_body)
    return {value.strip().strip("'\"") for value in values}


class WorkflowRunnerPolicyTests(unittest.TestCase):
    def test_security_gate_uses_exact_owner_dispatch_without_pull_request_target(self) -> None:
        source = (WORKFLOW.parent / "security-gate.yml").read_text(encoding="utf-8")
        self.assertNotIn("pull_request_target:", source)
        dispatch = event_block(source, "workflow_dispatch")
        self.assertIn("Exact source commit to scan as read-only data", dispatch)
        self.assertIn("pr_number:", dispatch)
        for job_name in ("status-pending", "scan-trusted", "container-images-trusted", "status"):
            job = job_block(source, job_name)
            self.assertIn("inputs.ref == github.sha", job, job_name)
            self.assertIn("inputs.pr_number", job, job_name)

    def test_all_workflow_jobs_have_explicit_bounded_timeouts(self) -> None:
        workflow_dir = WORKFLOW.parent
        for path in sorted(workflow_dir.glob("*.yml")):
            source = path.read_text(encoding="utf-8")
            starts = list(re.finditer(r"(?m)^  ([A-Za-z0-9_-]+):\n", source))
            for index, match in enumerate(starts):
                end = starts[index + 1].start() if index + 1 < len(starts) else len(source)
                block = source[match.start():end]
                if not re.search(r"(?m)^    runs-on:", block):
                    continue
                timeout = re.search(r"(?m)^    timeout-minutes: ([0-9]+)$", block)
                self.assertIsNotNone(timeout, f"{path.name}:{match.group(1)} has no timeout")
                self.assertGreater(int(timeout.group(1)), 0)
                self.assertLessEqual(int(timeout.group(1)), 360)

    def test_public_fork_release_note_validation_uses_trusted_main_workflow(
        self,
    ) -> None:
        workflow_dir = WORKFLOW.parent
        caller = (workflow_dir / "public-fork-pr.yml").read_text(encoding="utf-8")
        self.assertTrue(caller.startswith("# ng-runner-policy: private-jit-only-v1"))
        self.assertIn("pull_request:", caller)
        self.assertNotIn("pull_request_target:", caller)
        self.assertIn(
            "uses: snapetech-org/chaptarrng/.github/workflows/fork-safe-validation.yml@",
            caller,
        )
        pinned_workflow = re.search(
            r"uses: snapetech-org/chaptarrng/\.github/workflows/fork-safe-validation\.yml@([0-9a-f]{40})",
            caller,
        )
        self.assertIsNotNone(pinned_workflow)
        assert pinned_workflow is not None
        pinned_source = subprocess.check_output(
            [
                "git",
                "show",
                f"{pinned_workflow.group(1)}:.github/workflows/fork-safe-validation.yml",
            ],
            text=True,
            cwd=WORKFLOW.parents[2],
        )
        self.assertEqual(pinned_source, (workflow_dir / "fork-safe-validation.yml").read_text(encoding="utf-8"))
        self.assertIn("pool:public", caller)
        self.assertIn("pool:hybrid", caller)
        validator_source = (workflow_dir / "fork-safe-validation.yml").read_text(encoding="utf-8")
        self.assertNotIn("secrets:", caller)
        self.assertNotIn("secrets:", validator_source)

        validator = (workflow_dir / "fork-safe-validation.yml").read_text(encoding="utf-8")
        self.assertIn("github.event_name == 'pull_request'", validator)
        release_notes = job_block(validator, "release-notes")
        self.assertIn("group: public-fork-jit", release_notes)
        self.assertIn("public-pr-chaptarrng", release_notes)
        self.assertIn("ng-public-run-${{ github.run_id }}", release_notes)
        self.assertIn("github.event.pull_request.base.sha", release_notes)
        self.assertIn("runs-on:", release_notes)
        self.assertNotIn("ubuntu-24.04", release_notes)
        self.assertIn("persist-credentials: false", validator)

    def test_fork_safe_release_note_validation_uses_disposable_private_fork_runner(self) -> None:
        source = (WORKFLOW.parent / "fork-safe-validation.yml").read_text(encoding="utf-8")
        self.assertTrue(source.startswith("# ng-runner-policy: private-jit-only-v1"))
        job = job_block(source, "release-notes")
        self.assertIn("group: public-fork-jit", job)
        self.assertIn("public-pr-chaptarrng", job)
        self.assertIn("ng-public-run-${{ github.run_id }}", job)
        self.assertIn("self-hosted", job)
        self.assertNotIn("ubuntu-24.04", job)
        self.assertIn("github.event_name == 'pull_request'", job)
        self.assertIn("ref: ${{ github.event.pull_request.base.sha }}", job)
        self.assertIn("contents: read", job)
        self.assertIn("pull-requests: read", job)

    def test_security_gate_scans_builder_inputs_and_requires_the_full_image_matrix(self) -> None:
        workflow_dir = WORKFLOW.parent
        security_gate = (workflow_dir / "security-gate.yml").read_text(encoding="utf-8")
        scan_result_verifier = (Path(__file__).resolve().parent / "verify_security_image_scan_jobs.py").read_text(encoding="utf-8")
        image_action = (WORKFLOW.parents[1] / "actions/security-image-scan/action.yml").read_text(encoding="utf-8")
        source_action = (WORKFLOW.parents[1] / "actions/security-source-scan/action.yml").read_text(encoding="utf-8")
        self.assertFalse((workflow_dir / "security-audit-status.yml").exists())
        self.assertNotIn("pull_request_target:", security_gate)
        self.assertNotRegex(security_gate, r"(?m)^  pull_request:")
        image_names = (
            "product-amd64", "product-arm64", "product-armv7", "docker-build-input",
            "docker-build-optimized-input", "cross-builder-input", "m4b-test", "node-fixture",
            "x86-handoff-fixture", "python-fixture", "qbittorrent-fixture", "musl-handoff-fixture",
        )
        image_job = job_block(security_gate, "container-images-trusted")
        image_matrix = image_job.split("        include:", 1)[1].split("    permissions:", 1)[0]
        names = re.findall(r"(?m)^          - image: (.+)$", image_matrix)
        self.assertEqual(names, list(image_names), "container-images-trusted")
        x86_fixture = image_matrix.split("          - image: x86-handoff-fixture\n", 1)[1].split("          - image:", 1)[0]
        self.assertIn("platform: linux/amd64", x86_fixture)
        self.assertIn("qemu: false", x86_fixture)
        self.assertNotIn("container-images-untrusted:", security_gate)
        self.assertNotIn("scan-untrusted:", security_gate)
        self.assertIn("image: docker-build-input", image_matrix)
        self.assertIn("image: docker-build-optimized-input", image_matrix)
        self.assertIn("image: cross-builder-input", image_matrix)
        self.assertIn("target: deps", image_matrix)
        self.assertIn("target: dotnet-deps", image_matrix)
        self.assertIn("needs: [status-pending, scan-trusted, container-images-trusted]", security_gate)
        self.assertIn("expected exactly 12 successful base-controlled image scans", scan_result_verifier)
        self.assertIn("python3 scripts/verify_security_image_scan_jobs.py", security_gate)
        self.assertIn(
            '--run-id "$GITHUB_RUN_ID" --repository "$GITHUB_REPOSITORY"',
            security_gate,
        )
        self.assertIn("--severity HIGH,CRITICAL --exit-code 1", image_action)
        self.assertIn("allow-unsafe-pr-checkout: true", image_action)
        self.assertIn("allow-unsafe-pr-checkout: true", source_action)
        self.assertNotIn("cache-from:", image_action)
        self.assertNotIn("cache-to:", image_action)
        self.assertIn('[[ "$SOURCE_SHA" =~ ^[0-9a-fA-F]{40}$ ]]', (WORKFLOW.parents[1] / "actions/security-source-scan/action.yml").read_text(encoding="utf-8"))

    def test_security_scan_result_accepts_reusable_workflow_job_names(self) -> None:
        jobs = [
            {"name": f"security / {name}", "conclusion": "success"}
            for name in EXPECTED_IMAGE_SCAN_NAMES
        ]
        jobs.append({"name": "security / Container image scan (${{ matrix.image }})", "conclusion": "skipped"})

        verify_image_scan_jobs(jobs)

        mixed_names = [
            {"name": name, "conclusion": "success"}
            for name in EXPECTED_IMAGE_SCAN_NAMES
        ]
        verify_image_scan_jobs(mixed_names)

        with self.assertRaisesRegex(ValueError, "expected exactly 12"):
            verify_image_scan_jobs(jobs[1:])

        with self.assertRaisesRegex(ValueError, "expected exactly 12"):
            invalid_placeholder = jobs[:-1] + [
                {"name": "security / Container image scan (${{ matrix.image }})", "conclusion": "success"}
            ]
            verify_image_scan_jobs(invalid_placeholder)

        with self.assertRaisesRegex(ValueError, "expected exactly 12"):
            verify_image_scan_jobs(jobs[:-1] + [jobs[0]])

        failed_jobs = [
            {**job, "conclusion": "failure"} if index == 0 else job
            for index, job in enumerate(jobs)
        ]
        with self.assertRaisesRegex(ValueError, "expected exactly 12"):
            verify_image_scan_jobs(failed_jobs)

    def test_security_scan_result_retries_until_all_image_jobs_are_visible(self) -> None:
        jobs = [
            {"name": f"security / {name}", "conclusion": "success"}
            for name in EXPECTED_IMAGE_SCAN_NAMES
        ]
        snapshots = [jobs[:-1], jobs]
        sleeps: list[float] = []

        wait_for_image_scan_jobs(
            lambda: snapshots.pop(0),
            attempts=3,
            interval_seconds=5,
            sleep=sleeps.append,
        )

        self.assertEqual(sleeps, [5])

    def test_security_scan_result_fails_closed_when_job_listing_never_converges(self) -> None:
        jobs = [
            {"name": f"security / {name}", "conclusion": "success"}
            for name in sorted(EXPECTED_IMAGE_SCAN_NAMES)[:-1]
        ]
        sleeps: list[float] = []

        with self.assertRaisesRegex(ValueError, "did not converge after 2 snapshots"):
            wait_for_image_scan_jobs(
                lambda: jobs,
                attempts=2,
                interval_seconds=5,
                sleep=sleeps.append,
            )

        self.assertEqual(sleeps, [5])

    def test_security_image_builds_are_limited_to_main_and_exact_owner_dispatches(self) -> None:
        security_gate = (WORKFLOW.parent / "security-gate.yml").read_text(encoding="utf-8")
        trusted_image_job = job_block(security_gate, "container-images-trusted")
        status_job = job_block(security_gate, "status")

        self.assertIn("github.ref == 'refs/heads/main'", trusted_image_job)
        self.assertIn("github.actor == 'snapetech'", trusted_image_job)
        self.assertIn("inputs.pr_number != ''", trusted_image_job)
        self.assertIn("inputs.ref == github.sha", trusted_image_job)
        self.assertNotIn("ubuntu-24.04", security_gate)
        self.assertIn("persist-credentials: false", security_gate)
        self.assertIn("ref: ${{ env.SECURITY_POLICY_SHA }}", status_job)
        self.assertIn("persist-credentials: false", status_job)
        self.assertNotIn("workflow_run:", security_gate)
        self.assertIn("SECURITY_POLICY_SHA: ${{ github.sha }}", security_gate)
        self.assertEqual(security_gate.count("ref: ${{ env.SECURITY_POLICY_SHA }}"), 3)
        self.assertNotIn("ref: ${{ github.event.pull_request", security_gate)

    def test_trusted_release_security_jobs_use_private_jit_routes(self) -> None:
        security_gate = (WORKFLOW.parent / "security-gate.yml").read_text(encoding="utf-8")
        for name in ("status-pending", "scan-trusted", "container-images-trusted", "status"):
            job = job_block(security_gate, name)
            self.assertIn('"group":"ng-shared-main-jit"', job, name)
            self.assertIn('"self-hosted"', job, name)
            self.assertNotIn("runs-on: ubuntu-24.04", job, name)
        images = job_block(security_gate, "container-images-trusted")
        self.assertIn('"arm64"', images)
        self.assertIn('"x64"', images)
        release = (WORKFLOW.parent / "release.yml").read_text(encoding="utf-8")
        self.assertIn("uses: ./.github/workflows/security-gate.yml", job_block(release, "security"))

    def test_release_and_scan_builders_use_the_same_pinned_mirrors(self) -> None:
        publish = (WORKFLOW.parent / "docker-publish.yml").read_text(encoding="utf-8")
        scan = (WORKFLOW.parents[1] / "actions/security-image-scan/action.yml").read_text(encoding="utf-8")
        build = WORKFLOW.read_text(encoding="utf-8")
        for pattern in (
            r"image=mirror\.gcr\.io/moby/buildkit:[\w.-]+@sha256:[a-f0-9]{64}",
            r"image: mirror\.gcr\.io/tonistiigi/binfmt@sha256:[a-f0-9]{64}",
        ):
            expected = re.findall(pattern, build)
            self.assertEqual(len(expected), 1)
            for source in (scan, publish):
                self.assertEqual(re.findall(pattern, source), expected)
        self.assertRegex(publish, r"sbom: generator=mirror\.gcr\.io/docker/buildkit-syft-scanner:[\w.-]+@sha256:[a-f0-9]{64}")

    def test_semgrep_workflows_share_the_current_digest_pinned_image(self) -> None:
        workflow_dir = WORKFLOW.parent
        image = "mirror.gcr.io/semgrep/semgrep:1.185.0@sha256:67518c174185a2043fdbed16c70631b79209499b3671178e7194379b48295a0d"
        security_action = (WORKFLOW.parents[1] / "actions/security-source-scan/action.yml").read_text(encoding="utf-8")
        self.assertIn(image, security_action)
        for name in ("semgrep-community.yml",):
            source = (workflow_dir / name).read_text(encoding="utf-8")
            self.assertIn(image, source, name)

    def test_build_uses_private_dispatch_and_owner_pr_routes(self) -> None:
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?m)^  push:")
        release_call = event_block(source, "workflow_call")
        for field in ("action:", "runner_pool:", "release_tag:", "release_sha:"):
            self.assertIn(field, release_call)
        self.assertNotIn("pull_request_target:", source)
        self.assertIn("workflow_dispatch:", source)
        self.assertNotRegex(source, r"(?m)^  pull_request:")

        self.assertNotIn("  release-notes:", source)
        owner_validation = job_block(source, "owner-pr-validation")
        self.assertIn("node scripts/check-release-notes.mjs", owner_validation)

        build = job_block(source, "build")
        release_tag_step = step_block(build, "Verify exact release tag source")
        self.assertIn("shell: bash", release_tag_step)
        for token in (
            "github.ref == 'refs/heads/main'",
            "inputs.action == 'ci'",
            "inputs.action == 'publish'",
            "inputs.runner_pool == 'private'",
            "inputs.macos_runner_pool == 'private'",
            "inputs.windows_runner_pool == 'private'",
            "inputs.release_tag != ''",
            "inputs.release_sha != ''",
            "inputs.pr_sha != ''",
            "ref: ${{ inputs.action == 'publish' && inputs.release_tag != '' && inputs.release_sha || (inputs.pr_sha != '' && inputs.pr_sha || github.sha) }}",
            "Verify exact release tag source",
            'test "$(git rev-parse "refs/tags/${RELEASE_TAG}^{commit}")" = "$RELEASE_SHA"',
        ):
            self.assertIn(token, build)

    def test_build_matrix_requires_native_private_capacity_for_each_platform(self) -> None:
        source = WORKFLOW.read_text(encoding="utf-8")
        build = job_block(source, "build")
        runner = build.split("    runs-on:", 1)[1].split("    timeout-minutes:", 1)[0]
        self.assertNotIn("inputs.runner_pool == 'public'", runner)
        self.assertNotIn("windows-2025", runner)
        self.assertNotIn("macos-15-intel", runner)
        self.assertNotIn("ubuntu-22.04", runner)
        self.assertIn('"group":"ng-shared-main-jit"', build)
        self.assertIn('"group":"private-apple-builds"', build)
        self.assertIn('"macOS","X64","private-apple"', build)
        self.assertIn('"ng-shared-main-chaptarrng"', build)
        self.assertIn('"ng-main-run-{0}"', build)
        self.assertIn("github.run_id", build)
        self.assertIn('"group":"packer-windows"', build)
        self.assertIn('"on-demand"', build)
        self.assertIn('"ChaptarrNG"', build)
        self.assertIn('"gha-{0}-{1}-build"', build)
        self.assertNotIn("|| matrix.os", build)
        self.assertNotIn("TRUSTED_MAIN_RUNNERS_ENABLED", source)

    def test_m4b_test_image_build_sets_up_and_loads_buildx(self) -> None:
        source = WORKFLOW.read_text(encoding="utf-8")
        build = job_block(source, "build")
        buildx_step = step_block(build, "Set up Buildx for M4B test image")
        image_step = step_block(build, "Build tool-enabled M4B test image")
        self.assertIn("if: matrix.platform == 'linux-x64'", buildx_step)
        self.assertIn(
            "docker/setup-buildx-action@f87e5991a6d7451dcb8d9637bfbc97413f497069",
            buildx_step,
        )
        self.assertIn("driver: docker", buildx_step)
        self.assertIn(
            'bash packaging/scripts/download-m4b-tool-context.sh "$m4b_tool_context"',
            image_step,
        )
        self.assertIn(
            'docker buildx build --load --build-context "m4b-tool=$m4b_tool_context"',
            image_step,
        )
        dockerfile = (
            WORKFLOW.parents[2] / "integration" / "Dockerfile.m4b-test"
        ).read_text(encoding="utf-8")
        context_downloader = (
            WORKFLOW.parents[2]
            / "packaging"
            / "scripts"
            / "download-m4b-tool-context.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("COPY --from=m4b-tool /m4b-tool.phar", dockerfile)
        self.assertIn("COPY packaging/m4b-tool.lock /tmp/m4b-tool.lock", dockerfile)
        self.assertIn(". /tmp/m4b-tool.lock", dockerfile)
        self.assertIn("M4B_TOOL_FILE=/tmp/m4b-tool.phar", dockerfile)
        self.assertIn('source "$script_dir/../m4b-tool.lock"', context_downloader)
        self.assertLess(
            build.index("Set up Buildx for M4B test image"),
            build.index("Build tool-enabled M4B test image"),
        )

    def test_private_standard_image_builds_supply_the_verified_m4b_context(self) -> None:
        repository = WORKFLOW.parents[2]
        build_source = WORKFLOW.read_text(encoding="utf-8")
        image_job = job_block(build_source, "docker-image-build")
        prepare_context = step_block(image_job, "Prepare M4B tool context for standard image")
        build_image = step_block(image_job, "Build image for all published architectures without pushing")
        self.assertIn("packaging/scripts/download-m4b-tool-context.sh", prepare_context)
        self.assertIn(
            "build-contexts: m4b-tool=${{ steps.m4b-tool-context.outputs.path }}",
            build_image,
        )
        self.assertIn("if: always()", step_block(image_job, "Clean up standard image M4B tool context"))

        publish_source = (WORKFLOW.parent / "docker-publish.yml").read_text(encoding="utf-8")
        publish_job = job_block(publish_source, "build-and-push")
        self.assertIn(
            "packaging/scripts/download-m4b-tool-context.sh",
            step_block(publish_job, "Prepare M4B tool context for publication"),
        )
        self.assertIn(
            "build-contexts: m4b-tool=${{ steps.m4b-tool-context.outputs.path }}",
            step_block(publish_job, "Build and push Docker image"),
        )

        helm_handoff = (repository / "scripts/test_bookshelfng_helm_install_handoff.sh").read_text(encoding="utf-8")
        self.assertIn("download-m4b-tool-context.sh", helm_handoff)
        self.assertIn('--build-context "m4b-tool=$M4B_TOOL_CONTEXT"', helm_handoff)

        lock = (repository / "packaging/m4b-tool.lock").read_text(encoding="utf-8")
        for dockerfile in (
            repository / "Dockerfile.cross",
            repository / "Dockerfile.build",
            repository / "Dockerfile.build.optimized",
            repository / "integration/Dockerfile.m4b-test",
        ):
            source = dockerfile.read_text(encoding="utf-8")
            self.assertIn("FROM scratch AS m4b-tool", source, str(dockerfile))
            self.assertIn("ADD ${M4B_TOOL_URL} /m4b-tool.phar", source, str(dockerfile))
            self.assertIn("COPY --from=m4b-tool /m4b-tool.phar", source, str(dockerfile))
            self.assertIn("COPY packaging/m4b-tool.lock /tmp/m4b-tool.lock", source, str(dockerfile))
        self.assertIn(
            "ARG M4B_TOOL_URL=https://github.com/sandreas/m4b-tool/releases/download/v0.5.2/m4b-tool.phar",
            (repository / "Dockerfile.cross").read_text(encoding="utf-8"),
        )
        self.assertIn("M4B_TOOL_SHA256=a3ea9b81a4e8ce10ecc85c1fc712c982ba2622f2ed0318fb558dadfad4a590fa", lock)

    def test_m4b_tool_context_downloader_retries_and_checks_digest(self) -> None:
        downloader = (
            WORKFLOW.parents[2]
            / "packaging"
            / "scripts"
            / "download-m4b-tool-context.sh"
        )
        payload = b"pinned M4B test artifact"

        class TransientServerHandler(BaseHTTPRequestHandler):
            requests = 0

            def do_GET(self) -> None:
                type(self).requests += 1
                if type(self).requests == 1:
                    self.send_response(503)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: object) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), TransientServerHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            with tempfile.TemporaryDirectory() as temporary_directory:
                context = Path(temporary_directory) / "context"
                environment = os.environ.copy()
                environment.update(
                    {
                        "M4B_TOOL_URL_OVERRIDE": (
                            f"http://127.0.0.1:{server.server_port}/artifact"
                        ),
                        "M4B_TOOL_SHA256_OVERRIDE": hashlib.sha256(payload).hexdigest(),
                    }
                )
                result = subprocess.run(
                    ["bash", str(downloader), str(context)],
                    check=False,
                    capture_output=True,
                    env=environment,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((context / "m4b-tool.phar").read_bytes(), payload)
                self.assertEqual(TransientServerHandler.requests, 2)

                environment["M4B_TOOL_SHA256_OVERRIDE"] = "wrong"
                context = Path(temporary_directory) / "wrong-context"
                wrong_digest_result = subprocess.run(
                    ["bash", str(downloader), str(context)],
                    check=False,
                    capture_output=True,
                    env=environment,
                    text=True,
                )
                self.assertNotEqual(wrong_digest_result.returncode, 0)
                self.assertIn(
                    "SHA-256 verification failed for the pinned M4B tool",
                    wrong_digest_result.stderr,
                )
        finally:
            server.shutdown()
            server.server_close()

    def test_workflow_jobs_use_explicit_runner_routes(self) -> None:
        workflow_dir = WORKFLOW.parent
        for workflow_path in sorted(workflow_dir.glob("*.yml")):
            source = workflow_path.read_text(encoding="utf-8")
            lines = source.splitlines()
            self.assertNotIn("inputs.runner_pool == 'public'", source, str(workflow_path))
            self.assertNotIn("default: public", source, str(workflow_path))
            for index, line in enumerate(lines):
                if not re.match(r"^\s*runs-on:", line):
                    continue
                self.assertNotRegex(
                    line,
                    r"runs-on:\s*(?:ubuntu-|windows-|macos-)",
                    str(workflow_path),
                )
                self.assertNotRegex(
                    line,
                    r"\|\|\s*['\"]?(?:ubuntu-|windows-|macos-)|\|\|\s*matrix\.runner",
                    str(workflow_path),
                )
                if line.rstrip().endswith("runs-on: >-"):
                    block = "\n".join(lines[index : index + 8])
                    self.assertRegex(
                        block,
                        r"self-hosted|group|fromJSON",
                        f"{workflow_path}: {line}",
                    )
                    continue
                if line.rstrip().endswith("runs-on:"):
                    block = "\n".join(lines[index : index + 3])
                    self.assertIn("group:", block, str(workflow_path))
                else:
                    self.assertRegex(
                        line,
                        r"self-hosted|group|fromJSON|gvisor-sandbox",
                        f"{workflow_path}: {line}",
                    )

    def test_manual_release_defaults_to_private_linux_jit(self) -> None:
        release = (WORKFLOW.parent / "release.yml").read_text(encoding="utf-8")
        docker = (WORKFLOW.parent / "docker-publish.yml").read_text(encoding="utf-8")
        distribution = (WORKFLOW.parent / "release-distribution.yml").read_text(encoding="utf-8")
        validate = job_block(release, "validate")
        self.assertIn("inputs.action == 'publish'", validate)
        self.assertIn("inputs.runner_pool == 'private'", validate)
        self.assertIn(
            "group: release-${{ inputs.release_tag || github.ref_name }}\n  queue: max",
            release,
        )
        for name in ("publish-release", "publish-packages", "announce-discord"):
            publication_job = job_block(release, name)
            self.assertIn(
                "group: release-publish-${{ inputs.release_tag || github.ref_name }}",
                publication_job,
                name,
            )
            self.assertIn("cancel-in-progress: false", publication_job, name)
        for source in (release, distribution):
            self.assertIn('"group":"ng-shared-main-jit"', source)
            self.assertIn("inputs.runner_pool == 'private'", source)
            self.assertNotIn("inputs.runner_pool == 'public'", source)
        self.assertIn("Use private ephemeral JIT runners for every release job", release)
        self.assertIn("default: private", event_block(release, "workflow_dispatch"))
        self.assertIn("default: private", event_block(distribution, "workflow_dispatch"))
        run_name = release.split("run-name:", 1)[1].split("\non:", 1)[0]
        self.assertIn(
            "format('action:{0}:pool:{1}:tag:{2}', inputs.action, inputs.runner_pool, inputs.release_tag)",
            run_name,
        )
        self.assertNotIn("inputs.macos_runner_pool", run_name)
        self.assertNotIn("inputs.windows_runner_pool", run_name)
        for name in ("platform-runtime-packs", "standalone-assets", "rpm-source"):
            job = job_block(release, name)
            self.assertIn('"group":"ng-shared-main-jit"', job, name)
            self.assertIn("Verify checked-out release source", job, name)
        self.assertIn("sudo apt-get install --yes --no-install-recommends rpm", job_block(release, "rpm-source"))
        for name in ("require-release-readiness", "build-and-push"):
            self.assertIn('"group":"ng-shared-main-jit"', job_block(docker, name), name)
        self.assertIn("needs: require-release-readiness", job_block(docker, "build-and-push"))
        runtime_packs = job_block(release, "platform-runtime-packs")
        self.assertEqual(runtime_packs.count("- uses: actions/upload-artifact@"), 1)
        self.assertLess(
            runtime_packs.index("Qualify native x86 delegates, exception collection and nullable validation"),
            runtime_packs.index("- uses: actions/upload-artifact@"),
        )
        dotnet_setup = runtime_packs.split("- uses: actions/setup-dotnet@", 1)[1].split("\n    - ", 1)[0]
        self.assertNotIn("if: inputs.runtime_packs_run_id == ''", dotnet_setup)
        self.assertIn("if: always()", runtime_packs[runtime_packs.index("- uses: actions/upload-artifact@"):])
        self.assertIn("chaptarrng-windows-migration-installer", job_block(release, "windows-migration-installer"))
        publish = job_block(release, "publish-release")
        self.assertNotIn("installed-release-linux", publish)
        self.assertNotIn("installed-release-desktop", publish)

    def test_release_workflow_omits_bookshelf_installed_trial_jobs(self) -> None:
        release = (WORKFLOW.parent / "release.yml").read_text(encoding="utf-8")
        for name in ("installed-release-linux", "installed-release-desktop"):
            self.assertNotIn(f"  {name}:", release)
        publish = job_block(release, "publish-release")
        self.assertNotIn("installed-release-linux", publish)
        self.assertNotIn("installed-release-desktop", publish)
        self.assertIn("windows-migration-installer", publish)
        self.assertIn("Build BookshelfNG Windows migration installer", job_block(release, "windows-migration-installer"))

    def test_standalone_installed_linux_uses_private_exact_jit_route(self) -> None:
        source = (WORKFLOW.parent / "standalone-asset-validation.yml").read_text(encoding="utf-8")
        installed = job_block(source, "installed-linux")
        gate = installed.split("    if: >-", 1)[1].split("    timeout-minutes:", 1)[0]
        for token in (
            "github.event_name == 'workflow_dispatch'",
            "github.ref == 'refs/heads/main'",
            "inputs.action == 'ci'",
            "inputs.runner_pool == 'private'",
            "inputs.installed_handoff",
        ):
            self.assertIn(token, gate)
        self.assertIn("needs: [verify-runtime-pack-install, standalone, extra-standalone]", installed)
        self.assertEqual(installed.count("gha-{0}-{1}-installed-linux"), 2)
        self.assertEqual(installed.count("github.run_id, strategy.job-index"), 2)
        self.assertIn("max-parallel: 2", installed)

    def test_published_installed_handoff_uses_exact_release_assets(self) -> None:
        source = (WORKFLOW.parent / "published-installed-handoff.yml").read_text(encoding="utf-8")
        preflight = job_block(source, "preflight")
        installed = job_block(source, "installed-linux")
        for token in (
            "github.ref == 'refs/heads/main'",
            "fetch-depth: 0",
            'git merge-base --is-ancestor "$sha" refs/remotes/origin/main',
            ".isDraft == false and .isPrerelease == false",
        ):
            self.assertIn(token, preflight)
        for rid in ("linux-x64", "linux-arm64", "linux-musl-x64", "linux-musl-arm64", "linux-x86"):
            self.assertIn(f"rid: {rid}", installed)
        for token in (
            "ref: ${{ needs.preflight.outputs.sha }}",
            'gh release download "$RELEASE_TAG"',
            'sha256sum --check "$candidate.sha256"',
            "PREDECESSOR_SHA256",
            "test-bookshelf-standalone-handoff.py",
            "--candidate-revision \"$RELEASE_SHA\"",
            "uname -r > \"$RUNNER_TEMP/standalone-handoff/kernel-release.txt\"",
        ):
            self.assertIn(token, installed)
        self.assertNotIn("build-standalone.sh", installed)

    def test_bookshelfng_differential_uses_runner_temp_in_step_context(self) -> None:
        path = WORKFLOW.parent / "bookshelfng-api-differential.yml"
        source = path.read_text(encoding="utf-8")
        differential = job_block(source, "differential-smoke")
        job_environment = differential.split("    steps:", 1)[0]
        self.assertNotIn("runner.temp", job_environment)
        run_start = source.index(
            "      - name: Run read/write API differential"
        )
        upload_start = source.index(
            "      - name: Upload sanitized differential results and startup logs",
            run_start,
        )
        run_step = source[run_start:upload_start]
        self.assertIn("BOOKSHELFNG_DIFFERENTIAL_WORK_DIR: ${{ runner.temp }}", run_step)
        self.assertIn(
            "path: ${{ runner.temp }}/bookshelfng-api-differential-${{ github.run_id }}/evidence/",
            source,
        )

    def test_bookshelfng_differential_mounts_contract_comparator_in_isolated_runner(self) -> None:
        integration = WORKFLOW.parents[2] / "integration"
        runner = (integration / "run-bookshelfng-api-differential.sh").read_text(encoding="utf-8")
        compose = (integration / "bookshelfng-api-differential.compose.yml").read_text(encoding="utf-8")
        self.assertIn("export BOOKSHELFNG_API_CONTRACT_SCRIPT=", runner)
        self.assertIn("${BOOKSHELFNG_API_CONTRACT_SCRIPT:?", compose)
        self.assertIn("target: /harness/bookshelfng-api-contract.mjs", compose)

    def test_standalone_asset_validation_defaults_to_private_linux_jit(self) -> None:
        path = WORKFLOW.parent / "standalone-asset-validation.yml"
        source = path.read_text(encoding="utf-8")
        self.assertTrue(source.startswith("# ng-runner-policy: private-jit-only-v1"), path.name)
        dispatch = event_block(source, "workflow_dispatch")
        runner_pool = re.search(
            r"(?ms)^      runner_pool:\n(?P<body>.*?)(?=^      [A-Za-z0-9_-]+:|\Z)",
            dispatch,
        )
        self.assertIsNotNone(runner_pool, "runner_pool")
        self.assertIn("default: private", runner_pool.group("body"))
        self.assertNotIn("public", runner_pool.group("body"))
        self.assertNotIn("arm64_runner_pool", dispatch)

        for job_name in (
            "verify-runtime-pack-install",
            "frontend",
            "extra-platform-runtimes",
            "extra-standalone",
            "standalone",
        ):
            job = job_block(source, job_name)
            self.assertIn("inputs.runner_pool == 'private'", job, job_name)
            self.assertIn('"group":"ng-shared-main-jit"', job, job_name)
            self.assertNotIn("ubuntu-24.04", job, job_name)

        installed_linux = job_block(source, "installed-linux")
        self.assertRegex(
            installed_linux,
            r"(?s)matrix\.arch == 'arm64'.*?\[\"self-hosted\",\"linux\",\"arm64\".*?\|\|\s*fromJSON.*?\[\"self-hosted\",\"linux\",\"x64\"",
        )

    def test_standalone_installed_handoff_mounts_the_source_library_fixture(self) -> None:
        source = (WORKFLOW.parent / "standalone-asset-validation.yml").read_text(encoding="utf-8")
        installed = step_block(source, "Exercise installed archive and export evidence after consumers exit")
        self.assertIn('fixture_library="$RUNNER_TEMP/standalone-handoff/library"', installed)
        self.assertIn('mkdir -p "$fixture_library/Fixture Author/Ebooks"', installed)
        self.assertIn('"$fixture_library/Fixture Author/Audiobooks"', installed)
        self.assertIn('-v "$fixture_library:/library"', installed)
        self.assertIn('--exclude-legacy-x86-mam-indexer', installed)

    def test_macos_handoff_uses_native_private_apple_runners(self) -> None:
        path = WORKFLOW.parent / "bookshelfng-standalone-macos-acceptance.yml"
        source = path.read_text(encoding="utf-8")
        self.assertIn(
            "group: bookshelfng-standalone-macos-acceptance-${{ github.ref }}-${{ inputs.runner_pool }}-${{ inputs.architecture }}",
            source,
        )
        self.assertTrue(source.startswith("# ng-runner-policy: private-jit-only-v1"))
        self.assertIn('"macOS","X64","private-apple"', source)
        self.assertIn('"macOS","ARM64","private-apple"', source)
        self.assertNotIn("macos-15", source)

    def test_manual_titles_fit_exact_broker_grammar(self) -> None:
        for filename in ("build.yml", "bookshelfng-standalone-macos-acceptance.yml"):
            source = (WORKFLOW.parent / filename).read_text(encoding="utf-8")
            title = source.split("run-name:", 1)[1].split("\non:", 1)[0]
            self.assertIn("format('action:{0}:pool:{1}'", title)
            self.assertNotIn(":macos:", title)
            self.assertNotIn(":arch:", title)
        release = (WORKFLOW.parent / "release.yml").read_text(encoding="utf-8")
        preflight = job_block(release, "preflight")
        self.assertIn('git rev-parse "refs/tags/${TAG}^{commit}"', preflight)
        self.assertIn('git merge-base --is-ancestor "$RELEASE_SHA" "$GITHUB_SHA"', preflight)
        self.assertIn('"$WINDOWS_RUNNER_POOL" != private', preflight)

    def test_windows_release_jobs_use_explicit_compatible_routes(self) -> None:
        windows_release_jobs = (
            ("release.yml", "windows-migration-installer", "windows-migration-installer"),
            ("release-distribution.yml", "build-chocolatey", "build-chocolatey"),
            ("release-distribution.yml", "publish-chocolatey", "publish-chocolatey"),
        )
        for workflow_name, job_name, label_suffix in windows_release_jobs:
            source = (WORKFLOW.parent / workflow_name).read_text(encoding="utf-8")
            job = job_block(source, job_name)
            runner_match = re.search(r"(?m)^    runs-on: (?P<runner>[^\n]+)$", job)
            self.assertIsNotNone(runner_match, f"{workflow_name}:{job_name}")
            runner = runner_match.group("runner").replace("\\", "")
            if workflow_name == "release.yml":
                self.assertIn('"group":"packer-windows"', runner)
            self.assertIn('"group":"packer-windows"', runner)
            self.assertIn('"Windows","X64"', runner)
            self.assertNotRegex(runner, r"windows-2025|windows-latest")
            self.assertIn('"group":"packer-windows"', runner)
            self.assertIn('"on-demand"', runner)
            self.assertIn('"ChaptarrNG"', runner)
            self.assertIn(f'"gha-{{0}}-{label_suffix}"', runner)
            self.assertNotRegex(runner, r"windows-latest|ubuntu-latest|macos-[0-9]")

        for workflow_name in ("build.yml", "release.yml", "release-distribution.yml"):
            source = (WORKFLOW.parent / workflow_name).read_text(encoding="utf-8")
            self.assertNotRegex(source, r"(?m)^\s+runs-on: windows-latest\s*$")

    def test_native_platforms_require_matching_private_routes(self) -> None:
        source = (WORKFLOW.parent / "build.yml").read_text(encoding="utf-8")
        self.assertIn('"macOS","X64","private-apple"', job_block(source, "build"))
        self.assertNotRegex(job_block(source, "build"), r"macos-15-intel|macos-26-intel")
        for name in (
            "bookshelfng-standalone-windows-acceptance",
            "bookshelfng-api-differential",
            "windows-chocolatey-archive",
            "bookshelfng-standalone-macos-acceptance",
        ):
            source = (WORKFLOW.parent / f"{name}.yml").read_text(encoding="utf-8")
            self.assertTrue(source.startswith("# ng-runner-policy: private-jit-only-v1"), name)
            self.assertIn("self-hosted", source, name)
            self.assertNotRegex(source, r"(?m)^\s*(?:runs-on|runner):\s*(?:ubuntu-|windows-|macos-)", name)
            dispatch = event_block(source, "workflow_dispatch")
            self.assertIn("default: private", dispatch, name)
            self.assertNotIn("public", dispatch, name)
        macos = (WORKFLOW.parent / "bookshelfng-standalone-macos-acceptance.yml").read_text()
        self.assertIn("options: [all, x64, arm64]", macos)
        self.assertIn("inputs.architecture == 'x64'", macos)
        self.assertIn('"rid":"osx-arm64","architecture":"ARM64"', macos)
        macos_job = job_block(macos, "installed-handoff")
        self.assertIn("matrix.architecture == 'X64'", macos_job)
        self.assertIn('"macOS","ARM64","private-apple"', macos_job)
        self.assertIn('"macOS","X64","private-apple"', macos_job)

    def test_retired_automatic_audit_workflows_and_scripts_stay_removed(self) -> None:
        repository = WORKFLOW.parents[2]
        for path in (
            WORKFLOW.parent / "native-audit-acceptance.yml",
            WORKFLOW.parent / "audit-regressions.yml",
            repository / "scripts" / "test-native-audit-handoff.sh",
        ):
            self.assertFalse(path.exists(), str(path))

        build = (WORKFLOW.parent / "build.yml").read_text(encoding="utf-8")
        linux_build = job_block(build, "build")
        self.assertIn("Test first-run authentication startup", linux_build)
        self.assertIn("Run frontend and scanner policy regressions", linux_build)
        self.assertIn("Validate workflow syntax and runner contexts", linux_build)

    def test_release_build_and_distribution_workflows_are_private_jit_only(self) -> None:
        for workflow_name in ("build.yml", "release.yml", "release-distribution.yml"):
            source = (WORKFLOW.parent / workflow_name).read_text(encoding="utf-8")
            self.assertTrue(
                source.startswith(
                    "# ng-runner-policy: private-jit-only-v1\n# packer-windows-jit-v1"
                ),
                workflow_name,
            )
            self.assertNotIn("inputs.runner_pool == 'public'", source, workflow_name)
            self.assertNotIn("RUNNER_POOL != public", source, workflow_name)
            self.assertIn('"group":"ng-shared-main-jit"', source, workflow_name)

            dispatch = event_block(source, "workflow_dispatch")
            for field in ("runner_pool", "macos_runner_pool", "windows_runner_pool"):
                pool_input = re.search(
                    rf"(?ms)^      {field}:\n(?P<body>.*?)(?=^      [A-Za-z0-9_-]+:|\Z)",
                    dispatch,
                )
                if pool_input is not None:
                    self.assertIn("default: private", pool_input.group("body"), workflow_name)
                    self.assertNotIn("- public", pool_input.group("body"), workflow_name)

        build = (WORKFLOW.parent / "build.yml").read_text(encoding="utf-8")
        self.assertIn("inputs.runner_pool == 'private'", job_block(build, "build"))
        self.assertIn("inputs.macos_runner_pool == 'private'", job_block(build, "build"))
        self.assertIn('"group":"private-apple-builds"', job_block(build, "build"))
        self.assertIn("inputs.windows_runner_pool == 'private'", job_block(build, "build"))

    def test_release_dispatch_builds_the_exact_main_tag(self) -> None:
        source = (WORKFLOW.parent / "release.yml").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?m)^  push:")
        dispatch = event_block(source, "workflow_dispatch")
        for field, value in (("action", "publish"),):
            input_match = re.search(
                rf"(?ms)^      {field}:\n(?P<body>.*?)(?=^      [A-Za-z0-9_-]+:|\Z)",
                dispatch,
            )
            self.assertIsNotNone(input_match, field)
            self.assertIn("required: true", input_match.group("body"))
            self.assertIn(f"          - {value}", input_match.group("body"))
        pool_input = re.search(
            r"(?ms)^      runner_pool:\n(?P<body>.*?)(?=^      [A-Za-z0-9_-]+:|\Z)",
            dispatch,
        )
        self.assertIsNotNone(pool_input, "runner_pool")
        self.assertIn("          - private", pool_input.group("body"))
        self.assertIn("default: private", pool_input.group("body"))
        self.assertNotIn("public", pool_input.group("body"))
        self.assertIn("Use private ephemeral JIT runners", pool_input.group("body"))
        for field in ("macos_runner_pool", "windows_runner_pool"):
            input_match = re.search(
                rf"(?ms)^      {field}:\n(?P<body>.*?)(?=^      [A-Za-z0-9_-]+:|\Z)",
                dispatch,
            )
            self.assertIsNotNone(input_match, field)
            self.assertIn("default: private", input_match.group("body"))
            self.assertIn("          - private", input_match.group("body"))
            self.assertNotIn("          - public", input_match.group("body"))
        self.assertIn("release_tag:", dispatch)
        self.assertIn("required: true", dispatch)
        run_name = source.split("run-name:", 1)[1].split("\non:", 1)[0]
        self.assertIn("format('action:{0}:pool:{1}:tag:{2}'", run_name)
        self.assertIn("inputs.release_tag", run_name)

        preflight = job_block(source, "preflight")
        for token in (
            "github.ref == 'refs/heads/main'",
            "inputs.action == 'publish'",
            "inputs.runner_pool == 'private'",
            "RELEASE_TAG: ${{ inputs.release_tag }}",
            'TAG_VERSION="$(git show "refs/tags/$TAG:package.json"',
            'git merge-base --is-ancestor "$RELEASE_SHA" refs/remotes/origin/main',
            "release_sha=$RELEASE_SHA",
            "packaging/scripts/check_stable_release_version.py",
        ):
            self.assertIn(token, preflight)

        node_setup = preflight.index(
            "- name: Set up Node.js for Discord destination validation"
        )
        discord_validation = preflight.index("node scripts/inspect-discord-destination.mjs")
        self.assertLess(node_setup, discord_validation)
        self.assertIn(
            "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce",
            preflight,
        )
        self.assertIn("node-version: 26.13.1", preflight)
        self.assertIn(
            "NODE_USE_ENV_PROXY: ${{ inputs.runner_pool == 'private' && '1' || '0' }}",
            preflight,
        )

        validate = job_block(source, "validate")
        for token in (
            "action: publish",
            "runner_pool: ${{ inputs.runner_pool }}",
            "macos_runner_pool: ${{ inputs.macos_runner_pool }}",
            "windows_runner_pool: ${{ inputs.windows_runner_pool }}",
            "release_tag: ${{ needs.preflight.outputs.release_tag }}",
            "release_sha: ${{ needs.preflight.outputs.release_sha }}",
        ):
            self.assertIn(token, validate)

        release = job_block(source, "release")
        self.assertIn("ref: ${{ needs.preflight.outputs.release_sha }}", release)
        self.assertIn("EXPECTED_RELEASE_SHA: ${{ needs.preflight.outputs.release_sha }}", release)
        self.assertIn("RELEASE_TAG: ${{ needs.preflight.outputs.release_tag }}", release)
        self.assertIn("--full-output \"$full_changelog\"", release)
        self.assertIn("--max-length 120000", release)

        announce = job_block(source, "announce-discord")
        self.assertIn(
            "NODE_USE_ENV_PROXY: ${{ inputs.runner_pool == 'private' && '1' || '0' }}",
            announce,
        )
        manual_announce = (WORKFLOW.parent / "discord-announcement.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "NODE_USE_ENV_PROXY: ${{ inputs.runner_pool == 'private' && '1' || '0' }}",
            job_block(manual_announce, "announce"),
        )
        self.assertIn('gh release upload "$TAG" "$full_changelog" --clobber', release)

        windows = job_block(source, "windows-migration-installer")
        for token in (
            "github.ref == 'refs/heads/main'",
            "inputs.action == 'publish'",
            "inputs.runner_pool == 'private'",
            "needs: [preflight, release, standalone-assets]",
        ):
            self.assertIn(token, windows)

        publisher = job_block(source, "publish-release")
        self.assertIn("EXPECTED_RELEASE_TAG: ${{ needs.preflight.outputs.release_tag }}", publisher)
        self.assertIn('"$RELEASE_TAG" != "$EXPECTED_RELEASE_TAG"', publisher)
        for token in (
            "always()",
            "needs.standalone-assets.result == 'success'",
            "needs.rpm-source.result == 'success'",
            "needs.windows-migration-installer.result",
            "needs.legacy-desktop-candidates.result",
        ):
            self.assertIn(token, publisher)

        packages = job_block(source, "publish-packages")
        self.assertIn("action: publish", packages)
        self.assertIn("runner_pool: ${{ inputs.runner_pool }}", packages)

    def test_distribution_dispatch_requires_private_jit_for_every_channel(self) -> None:
        source = (WORKFLOW.parent / "release-distribution.yml").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?m)^  push:")
        dispatch = event_block(source, "workflow_dispatch")
        for field, value in (("action", "publish"), ("runner_pool", "private")):
            input_match = re.search(
                rf"(?ms)^      {field}:\n(?P<body>.*?)(?=^      [A-Za-z0-9_-]+:|\Z)",
                dispatch,
            )
            self.assertIsNotNone(input_match, field)
            self.assertIn("required: true", input_match.group("body"))
            self.assertIn(f"          - {value}", input_match.group("body"))
            if field == "runner_pool":
                self.assertIn("default: private", input_match.group("body"))
                self.assertNotIn("          - public", input_match.group("body"))
        call = event_block(source, "workflow_call")
        self.assertIn("action:", call)
        self.assertIn("runner_pool:", call)
        run_name = source.split("run-name:", 1)[1].split("\non:", 1)[0]
        self.assertIn("inputs.action", run_name)
        self.assertIn("inputs.runner_pool", run_name)
        self.assertNotIn("inputs.tag", run_name)

        target = job_block(source, "release-target")
        self.assertIn("fetch-depth: 0", target)
        for token in (
            "github.ref == 'refs/heads/main'",
            "inputs.action == 'publish'",
            "inputs.runner_pool == 'private'",
            "EVENT_NAME: ${{ github.event_name }}",
            "ACTION: ${{ inputs.action }}",
            "RUNNER_POOL: ${{ inputs.runner_pool }}",
            'git merge-base --is-ancestor "$release_sha" refs/remotes/origin/main',
        ):
            self.assertIn(token, target)

        credentials = job_block(source, "credentials")
        self.assertIn("needs: [release-target]", credentials)
        self.assertLess(
            credentials.index("actions/checkout@"),
            credentials.index("packaging/scripts/validate-release-publisher-config.sh publishers"),
        )
        for name in ("build-chocolatey", "publish-chocolatey"):
            job = job_block(source, name)
            for token in (
                "github.ref == 'refs/heads/main'",
                "inputs.action == 'publish'",
                "inputs.runner_pool == 'private'",
                '"group":"packer-windows"',
            ):
                self.assertIn(token, job)

    def test_buildkit_proxy_is_limited_to_private_trusted_main_and_release_jobs(self) -> None:
        source = WORKFLOW.read_text(encoding="utf-8")
        docker_job = job_block(source, "docker-image-build")
        expected_proxy_gate = "BUILDKIT_EGRESS_PROXY: ${{ inputs.runner_pool == 'private' && (github.ref == 'refs/heads/main' || startsWith(github.ref, 'refs/tags/v')) && 'http://10.0.2.100:3128' || '' }}"
        self.assertIn(expected_proxy_gate, docker_job)

        buildx = step_block(source, "Set up Docker Buildx")
        build = step_block(
            source, "Build image for all published architectures without pushing"
        )
        for proxy_name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            self.assertIn(
                f"env.{proxy_name}=${{{{ env.BUILDKIT_EGRESS_PROXY }}}}", buildx
            )
            self.assertIn(
                f"{proxy_name}=${{{{ env.BUILDKIT_EGRESS_PROXY }}}}", build
            )
        buildx_driver_options = [
            line.strip()
            for line in buildx.splitlines()
            if line.strip().startswith("env.")
        ]
        self.assertTrue(buildx_driver_options)
        self.assertTrue(all("," not in option for option in buildx_driver_options))
        self.assertIn("NO_PROXY=localhost,127.0.0.1", build)

    def test_installed_helm_handoff_uses_the_private_proxy_only_on_private_runners(self) -> None:
        helm_workflow = (WORKFLOW.parent / "helm-handoff.yml").read_text(encoding="utf-8")
        installed_handoff = WORKFLOW.parents[2] / "scripts" / "test_bookshelfng_helm_install_handoff.sh"
        script = installed_handoff.read_text(encoding="utf-8")
        expected_proxy_gate = "BUILDKIT_EGRESS_PROXY: ${{ inputs.runner_pool == 'private' && github.ref == 'refs/heads/main' && 'http://10.0.2.100:3128' || '' }}"

        self.assertIn(expected_proxy_gate, helm_workflow)
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            self.assertIn(
                f'--build-arg "{name}=${{BUILDKIT_EGRESS_PROXY}}"',
                script,
            )
        self.assertIn("--build-arg NO_PROXY=localhost,127.0.0.1", script)
        self.assertIn("--build-arg no_proxy=localhost,127.0.0.1", script)

    def test_owner_pr_dispatch_validates_metadata_before_private_build(self) -> None:
        source = WORKFLOW.read_text(encoding="utf-8")

        self.assertIn("workflow_dispatch:", source)
        self.assertNotRegex(source, r"(?m)^  push:")
        self.assertNotRegex(source, r"(?m)^  pull_request:")
        self.assertNotIn("pull_request_target:", source)
        self.assertNotIn("dispatch-owner-pr:", source)
        self.assertNotIn("target_run_id", source)
        self.assertNotIn("owner-pr:{0}", source)

        policy = job_block(source, "private-runner-policy")
        self.assertIn("github.ref == 'refs/heads/main'", policy)
        self.assertIn("gha-{0}-private-runner-policy", policy)

        validation = job_block(source, "owner-pr-validation")
        self.assertIn("github.actor == 'github-actions[bot]'", validation)
        self.assertIn("inputs.action == 'ci'", validation)
        self.assertIn("inputs.runner_pool == 'private'", validation)
        self.assertIn('"group":"ng-shared-main-jit"', validation)
        self.assertIn("pulls/{number}", validation)
        self.assertIn("head_repo.get(\"full_name\")", validation)
        self.assertIn("pr.get(\"merged\") is True", validation)
        self.assertIn("ref: ${{ inputs.pr_sha }}", validation)
        self.assertIn("persist-credentials: false", validation)
        self.assertIn("test \"$(git rev-parse HEAD)\" = \"$EXPECTED_PR_SHA\"", validation)
        self.assertIn("node scripts/check-release-notes.mjs", validation)
        self.assertIn("python3 scripts/test_workflow_runner_policy.py", validation)

        build = job_block(source, "build")
        self.assertIn("needs: [owner-pr-validation]", build)
        self.assertIn("needs.owner-pr-validation.result == 'success'", build)
        self.assertIn("inputs.pr_sha != ''", build)
        self.assertIn("inputs.pr_sha != '' && inputs.pr_sha || github.sha", build)

        reporter = job_block(source, "report-owner-pr-check")
        self.assertIn("checks: write", reporter)
        self.assertIn("name: Report trusted owner PR validation", reporter)
        self.assertIn('"name": "ChaptarrNG owner PR validation"', reporter)

        sync = (WORKFLOW.parent / "sync-unraid-legacy-ghcr.yml").read_text(encoding="utf-8")
        self.assertIn("default: private", sync)
        self.assertIn("inputs.runner_pool == 'private'", sync)
        self.assertIn('"group":"ng-shared-main-jit"', sync)
        self.assertNotIn("ubuntu-24.04", sync)

        release = (WORKFLOW.parent / "release.yml").read_text(encoding="utf-8")
        release_validation = job_block(release, "validate")
        for permission in (
            "actions: write",
            "checks: write",
            "contents: read",
            "pull-requests: read",
        ):
            self.assertIn(permission, release_validation)

    def test_dependency_review_uses_private_jit_runner(self) -> None:
        source = (WORKFLOW.parent / "dependency-review.yml").read_text(encoding="utf-8")
        job = job_block(source, "dependency-review")

        self.assertIn('"group":"ng-shared-main-jit"', job)
        self.assertIn('"gha-{0}-dependency-review"', job)
        self.assertNotIn("ubuntu-24.04", job)
        self.assertIn("contents: read", source)
        self.assertIn("pull-requests: read", source)
        self.assertNotIn("secrets:", source)

    def test_dispatches_expose_their_authorized_runner_pools(self) -> None:
        workflows = (
            (WORKFLOW, "ci", WORKFLOW.read_text(encoding="utf-8")),
            (
                WORKFLOW.parent / "helm-handoff.yml",
                "ci",
                (WORKFLOW.parent / "helm-handoff.yml").read_text(encoding="utf-8"),
            ),
            (
                WORKFLOW.parent / "security.yml",
                "scan",
                (WORKFLOW.parent / "security.yml").read_text(encoding="utf-8"),
            ),
            (
                WORKFLOW.parent / "semgrep-community.yml",
                "scan",
                (WORKFLOW.parent / "semgrep-community.yml").read_text(encoding="utf-8"),
            ),
            (
                WORKFLOW.parent / "standalone-asset-validation.yml",
                "ci",
                (WORKFLOW.parent / "standalone-asset-validation.yml").read_text(encoding="utf-8"),
            ),
            (
                WORKFLOW.parent / "bookshelfng-api-differential.yml",
                "ci",
                (WORKFLOW.parent / "bookshelfng-api-differential.yml").read_text(encoding="utf-8"),
            ),
            (
                WORKFLOW.parent / "bookshelfng-standalone-windows-acceptance.yml",
                "ci",
                (WORKFLOW.parent / "bookshelfng-standalone-windows-acceptance.yml").read_text(encoding="utf-8"),
            ),
            (
                WORKFLOW.parent / "bookshelfng-standalone-macos-acceptance.yml",
                "ci",
                (WORKFLOW.parent / "bookshelfng-standalone-macos-acceptance.yml").read_text(encoding="utf-8"),
            ),
            (
                WORKFLOW.parent / "windows-chocolatey-archive.yml",
                "ci",
                (WORKFLOW.parent / "windows-chocolatey-archive.yml").read_text(encoding="utf-8"),
            ),
            (
                WORKFLOW.parent / "trivy-filesystem.yml",
                "scan",
                (WORKFLOW.parent / "trivy-filesystem.yml").read_text(encoding="utf-8"),
            ),
        )
        for path, action, source in workflows:
            dispatch = event_block(source, "workflow_dispatch")
            if path.name == "helm-handoff.yml":
                self.assertNotRegex(source, r"(?m)^  push:")
            for field, options in (("action", (action,)), ("runner_pool", ("private",))):
                input_match = re.search(
                    rf"(?ms)^      {field}:\n(?P<body>.*?)(?=^      [A-Za-z0-9_-]+:|\Z)",
                    dispatch,
                )
                self.assertIsNotNone(input_match, f"{path.name}: missing {field}")
                input_body = input_match.group("body")
                self.assertIn("required: true", input_body, f"{path.name}: {field}")
                self.assertIn("type: choice", input_body, f"{path.name}: {field}")
                for option in options:
                    self.assertIn(
                        option,
                        choice_options(input_body),
                        f"{path.name}: {field}",
                    )
                if field == "runner_pool":
                    self.assertIn("default: private", input_body, f"{path.name}: {field}")
                    self.assertNotIn("public", input_body, f"{path.name}: {field}")

            run_name = source.split("run-name:", 1)[1].split("\non:", 1)[0]
            self.assertIn("inputs.action", run_name, path.name)
            self.assertIn("inputs.runner_pool", run_name, path.name)
            self.assertIn("action:", run_name, path.name)
            self.assertIn("pool:", run_name, path.name)

    def test_fedora_rpm_acceptance_is_an_exact_head_private_dispatch(self) -> None:
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("rpm_bridge_only:", source)
        self.assertIn("inputs.rpm_bridge_only != true", job_block(source, "build"))

        rpm_bridge_path = (
            WORKFLOW.parents[2]
            / "packaging"
            / "scripts"
            / "test-build-bookshelfng-rpm-bridge.sh"
        )
        rpm_bridge = rpm_bridge_path.read_text(encoding="utf-8")
        self.assertIn("src/Directory.Build.props", rpm_bridge)
        self.assertIn("candidate-version.txt", rpm_bridge)
        self.assertIn("CHAPTARRNG_CANDIDATE_VERSION=$candidate_version", rpm_bridge)
        self.assertIn("ChaptarrNG-$candidate_version-linux-x64.tar.gz", rpm_bridge)
        self.assertIn('"$candidate_version"', rpm_bridge)
        self.assertNotIn("0.9.977", rpm_bridge)

        rpm_job = job_block(source, "rpm-bridge-acceptance")
        for token in (
            "github.event_name == 'workflow_dispatch'",
            "inputs.rpm_bridge_only == true",
            "github.ref == 'refs/heads/main'",
            "inputs.runner_pool == 'private'",
            '"group":"ng-shared-main-jit"',
            '"gha-{0}-rpm-bridge-acceptance"',
            "ref: ${{ github.sha }}",
            'test "$(git rev-parse HEAD)" = "$GITHUB_SHA"',
            "TASK_SCRATCH_DIR",
            "packaging/scripts/test-build-bookshelfng-rpm-bridge.sh",
        ):
            self.assertIn(token, rpm_job)
        self.assertNotIn("ubuntu-24.04", rpm_job)

        self.assertIn("inputs.rpm_bridge_only != true", job_block(source, "postgres-migrations"))
        self.assertIn("inputs.rpm_bridge_only != true", job_block(source, "docker-image-build"))

    def test_legacy_channel_contracts_are_an_exact_head_private_dispatch(self) -> None:
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("channel_contracts_only:", source)
        self.assertIn("inputs.channel_contracts_only != true", job_block(source, "build"))
        job = job_block(source, "channel-contracts")
        for token in (
            "github.event_name == 'workflow_dispatch'",
            "inputs.channel_contracts_only == true",
            "github.ref == 'refs/heads/main'",
            "inputs.runner_pool == 'private'",
            '"group":"ng-shared-main-jit"',
            '"gha-{0}-channel-contracts"',
            "ref: ${{ github.sha }}",
            'test "$(git rev-parse HEAD)" = "$GITHUB_SHA"',
            "node --test packaging/scripts/test-bookshelf-legacy-channels.mjs",
            "python3 scripts/test_workflow_runner_policy.py",
        ):
            self.assertIn(token, job)
        self.assertNotIn("ubuntu-24.04", job)
        self.assertIn("inputs.channel_contracts_only != true", job_block(source, "postgres-migrations"))
        self.assertIn("inputs.channel_contracts_only != true", job_block(source, "docker-image-build"))

    def test_security_scans_are_private_jit_only(self) -> None:
        workflow_dir = WORKFLOW.parent
        for workflow_name, job_name in (("security.yml", "trivy"), ("trivy-filesystem.yml", "trivy"), ("semgrep-community.yml", "semgrep")):
            source = (workflow_dir / workflow_name).read_text(encoding="utf-8")
            scan = job_block(source, job_name)
            self.assertIn("github.event_name == 'workflow_dispatch'", scan)
            self.assertIn("inputs.action == 'scan'", scan)
            self.assertIn("github.ref == 'refs/heads/main'", scan)
            self.assertIn("inputs.runner_pool == 'private'", scan)
            self.assertIn('"group":"ng-shared-main-jit"', scan)
            self.assertNotIn("ubuntu-24.04", scan)
            self.assertNotIn("pull_request_target:", source)
        workflow_name = "semgrep-community.yml"
        source = (workflow_dir / workflow_name).read_text(encoding="utf-8")
        job = job_block(source, "semgrep")
        runner_match = re.search(r"(?m)^    runs-on: (?P<runner>[^\n]+)$", job)
        self.assertIsNotNone(runner_match, workflow_name)
        runner = runner_match.group("runner").replace("\\", "")
        self.assertIn('"group":"ng-shared-main-jit"', runner)
        self.assertIn('"self-hosted"', runner)
        self.assertIn('"ng-main-run-{0}"', runner)
        self.assertNotIn("ubuntu-latest", runner)
        semgrep = (workflow_dir / "semgrep-community.yml").read_text(encoding="utf-8")
        self.assertIn("docker info", semgrep)
        self.assertIn("docker run", semgrep)

    def test_playwright_install_uses_linux_dependencies(self) -> None:
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("Install Chromium and system dependencies on Linux", source)
        self.assertIn("install --with-deps chromium", source)
        self.assertNotIn("runner.environment", source)
        linux_install = step_block(source, "Install Chromium and system dependencies on Linux")
        self.assertNotIn("pwsh", linux_install)
        self.assertIn('"$driver/node/linux-x64/node"', linux_install)
        self.assertIn('"$driver/package/cli.js"', linux_install)

    def test_postgres_restore_uses_client_matching_server_major(self) -> None:
        source = WORKFLOW.read_text(encoding="utf-8")
        migrations = job_block(source, "postgres-migrations")
        python_setup = step_block(source, "Set up Python for PostgreSQL acceptance tools")
        self.assertIn("actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0", python_setup)
        self.assertIn("python-version: '3.13'", python_setup)
        self.assertNotRegex(python_setup, r"(?m)^\s*cache:")
        self.assertLess(
            migrations.index("Set up Python for PostgreSQL acceptance tools"),
            migrations.index("Use the service image for PostgreSQL clients"),
        )
        self.assertIn("image: docker.io/library/postgres:16-bookworm@sha256:", migrations)
        self.assertIn("CHAPTARRNG_POSTGRES_IMAGE: docker.io/library/postgres:16-bookworm@sha256:", migrations)
        self.assertIn("path: workflow-tools", migrations)
        self.assertIn('bash "$POSTGRES_VALIDATION_ROOT/scripts/setup-postgres-test-tools.sh"', migrations)
        self.assertIn("secrets.DOCKERHUB_USERNAME", migrations)
        self.assertIn("secrets.DOCKERHUB_TOKEN", migrations)
        self.assertIn("scripts/requirements.txt", migrations)
        tools = (WORKFLOW.parents[2] / "scripts/setup-postgres-test-tools.sh").read_text()
        self.assertIn("public\\.ecr\\.aws/docker|docker\\.io", tools)
        self.assertIn('"$CHAPTARRNG_POSTGRES_IMAGE" "$tool" "$@"', tools)
        self.assertIn("GITHUB_PATH", tools)
        self.assertIn("Chaptarr__Postgres__MainDb: acceptance-main", migrations)
        self.assertIn("CHAPTARRNG_KEEP_POSTGRES_EVIDENCE: 'true'", migrations)

        release_workflow = (WORKFLOW.parent / "release.yml").read_text(encoding="utf-8")
        release_validate = job_block(release_workflow, "validate")
        self.assertIn("DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}", release_validate)
        self.assertIn("DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}", release_validate)

        postgres_acceptance = (WORKFLOW.parent / "postgres-acceptance.yml").read_text(encoding="utf-8")
        postgres_python_setup = step_block(postgres_acceptance, "Set up Python for PostgreSQL acceptance tools")
        self.assertIn("actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0", postgres_python_setup)
        self.assertIn("python-version: '3.13'", postgres_python_setup)
        self.assertLess(
            postgres_acceptance.index("Set up Python for PostgreSQL acceptance tools"),
            postgres_acceptance.index("Use the service image for PostgreSQL clients"),
        )
        self.assertIn("docker.io/library/postgres:16-bookworm@sha256:", postgres_acceptance)
        self.assertIn("docker.io/library/postgres:17-bookworm@sha256:", postgres_acceptance)
        self.assertIn("username: ${{ secrets.DOCKERHUB_USERNAME }}", postgres_acceptance)
        self.assertIn("password: ${{ secrets.DOCKERHUB_TOKEN }}", postgres_acceptance)

    def test_postgres_client_setup_accepts_only_pinned_official_registry_images(self) -> None:
        script = WORKFLOW.parents[2] / "scripts/setup-postgres-test-tools.sh"
        valid_images = (
            "public.ecr.aws/docker/library/postgres:16-bookworm@sha256:" + "a" * 64,
            "docker.io/library/postgres:17-bookworm@sha256:" + "b" * 64,
        )
        invalid_images = (
            "docker.io/library/postgres:16-bookworm",
            "attacker.example/library/postgres:16-bookworm@sha256:" + "a" * 64,
            "docker.io/other/postgres:16-bookworm@sha256:" + "a" * 64,
        )
        with tempfile.TemporaryDirectory(prefix="postgres-client-setup-test-") as temporary:
            root = Path(temporary)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            (fake_bin / "python3").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (fake_bin / "docker").write_text("#!/bin/sh\nprintf 'Docker version test\\n'\n", encoding="utf-8")
            (fake_bin / "python3").chmod(0o755)
            (fake_bin / "docker").chmod(0o755)

            def run(image: str) -> subprocess.CompletedProcess[str]:
                runner_temp = root / ("runner-" + str(len(list(root.glob("runner-*")))))
                runner_temp.mkdir()
                github_path = root / (runner_temp.name + ".github-path")
                github_env = root / (runner_temp.name + ".github-env")
                env = os.environ.copy()
                env.update(
                    {
                        "PATH": f"{fake_bin}{os.pathsep}{env['PATH']}",
                        "RUNNER_TEMP": str(runner_temp),
                        "GITHUB_PATH": str(github_path),
                        "GITHUB_ENV": str(github_env),
                        "CHAPTARRNG_POSTGRES_IMAGE": image,
                    }
                )
                return subprocess.run(
                    ["bash", str(script)],
                    cwd=WORKFLOW.parents[2],
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )

            for image in valid_images:
                with self.subTest(image=image.split("@", 1)[0]):
                    result = run(image)
                    self.assertEqual(result.returncode, 0, result.stderr)
            for image in invalid_images:
                with self.subTest(image=image):
                    self.assertNotEqual(run(image).returncode, 0)

    def test_hardened_tool_download_retries_transient_errors_and_checks_digest(self) -> None:
        downloader = (
            WORKFLOW.parents[2] / "packaging" / "scripts" / "build-hardened-linux-tools.sh"
        ).read_text(encoding="utf-8")
        self.assertIn('if [[ -n "${M4B_TOOL_FILE:-}" ]]', downloader)
        self.assertIn("sha256sum --check --status", downloader)
        _, marker, remainder = downloader.partition("download_verified() {")
        self.assertTrue(marker)
        body, closing, _ = remainder.partition("\n}")
        self.assertTrue(closing)
        function = "download_verified() {" + body + "\n}"
        for option in (
            "--connect-timeout 30",
            "--max-time 300",
            "--retry 3",
            "--retry-all-errors",
            "--retry-delay 5",
            "--retry-max-time 1200",
            "sha256sum --check --status",
        ):
            self.assertIn(option, function)

        payload = b"pinned test artifact"

        class TransientServerHandler(BaseHTTPRequestHandler):
            requests = 0

            def do_GET(self) -> None:
                type(self).requests += 1
                if type(self).requests == 1:
                    self.send_response(503)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: object) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), TransientServerHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            with tempfile.TemporaryDirectory() as temporary_directory:
                output = Path(temporary_directory) / "artifact.phar"
                environment = os.environ.copy()
                environment.update(
                    {
                        "TEST_URL": f"http://127.0.0.1:{server.server_port}/artifact",
                        "TEST_SHA256": hashlib.sha256(payload).hexdigest(),
                        "TEST_OUTPUT": str(output),
                    }
                )
                command = (
                    function
                    + '\ndownload_verified "$TEST_URL" "$TEST_SHA256" "$TEST_OUTPUT"'
                )
                result = subprocess.run(
                    ["bash", "-c", command],
                    check=False,
                    capture_output=True,
                    env=environment,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(output.read_bytes(), payload)
                self.assertEqual(TransientServerHandler.requests, 2)

                wrong_digest_result = subprocess.run(
                    [
                        "bash",
                        "-c",
                        function
                        + '\ndownload_verified "$TEST_URL" "wrong" "$TEST_OUTPUT"',
                    ],
                    check=False,
                    capture_output=True,
                    env=environment,
                    text=True,
                )
                self.assertNotEqual(wrong_digest_result.returncode, 0)
                self.assertIn("SHA-256 verification failed", wrong_digest_result.stderr)
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=2)
        self.assertFalse(server_thread.is_alive())

    def test_frontend_build_runs_after_tests_and_before_publish(self) -> None:
        build = job_block(WORKFLOW.read_text(encoding="utf-8"), "build")

        tests = build.index("- name: Test\n")
        frontend_build = build.index("- name: Build frontend")
        publish = build.index("- name: Publish")

        self.assertIn(
            "dotnet test src/Chaptarr.Core.Test/Chaptarr.Core.Test.csproj",
            build[tests:frontend_build],
        )
        self.assertLess(frontend_build, publish)


if __name__ == "__main__":
    unittest.main()

