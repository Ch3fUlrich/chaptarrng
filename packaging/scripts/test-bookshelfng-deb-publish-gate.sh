#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
release_workflow="$repo_root/.github/workflows/release.yml"
distribution_workflow="$repo_root/.github/workflows/release-distribution.yml"

release_events="$(sed -n '/^on:/,/^permissions:/p' "$release_workflow")"
grep -Fq '  workflow_dispatch:' <<< "$release_events"
grep -Fq '          - publish' <<< "$release_events"
grep -Fq '          - private' <<< "$release_events"
if grep -Fq '          - public' <<< "$release_events"; then
  echo 'Stable release jobs must use private JIT runner pools only.' >&2
  exit 1
fi
grep -Fq '      release_tag:' <<< "$release_events"
release_tag_input="$(sed -n '/      release_tag:/,/^permissions:/p' "$release_workflow")"
grep -Fq 'Exact existing stable release tag to validate and build' <<< "$release_tag_input"
grep -Fq '        required: true' <<< "$release_tag_input"
grep -Fq '        type: string' <<< "$release_tag_input"
if grep -Fq '  push:' <<< "$release_events"; then
  echo 'Stable releases must be admitted through the private main-branch dispatch.' >&2
  exit 1
fi
grep -Fq 'release_requested: ${{ steps.release-request.outputs.release_requested }}' "$release_workflow"
grep -Fq 'gh release list --limit 100' "$release_workflow"
preflight_steps="$(sed -n '/^  preflight:/,/^  validate:/p' "$release_workflow")"
grep -Fq 'python3 packaging/scripts/check_stable_release_version.py' <<< "$preflight_steps"
grep -Fq 'git show-ref --verify --quiet "refs/tags/$TAG"' <<< "$preflight_steps"
grep -Fq 'RELEASE_SHA="$(git rev-parse "refs/tags/${TAG}^{commit}")"' <<< "$preflight_steps"
grep -Fq 'git merge-base --is-ancestor "$RELEASE_SHA" "$GITHUB_SHA"' <<< "$preflight_steps"
grep -Fq 'if ! git merge-base --is-ancestor "$RELEASE_SHA" refs/remotes/origin/main; then' <<< "$preflight_steps"
if grep -Fq 'gh release list' <<< "$preflight_steps"; then
  echo 'The release preflight must not depend on the GitHub CLI package.' >&2
  exit 1
fi
for workflow in "$repo_root/.github/workflows/build.yml" \
  "$repo_root/.github/workflows/docker-publish.yml" \
  "$release_workflow" "$repo_root/.github/workflows/release-distribution.yml"; do
  if [[ "$workflow" == "$repo_root/.github/workflows/build.yml" ]]; then
    chromium_step="$(sed -n '/^    - name: Install Chromium and system dependencies on Linux$/,/^    - name: Verify Unraid package sync stays off feature branches$/p' "$workflow")"
    if grep -Fq 'sudo apt-get' "$workflow" && {
      ! grep -Fq "if: runner.os == 'Linux'" <<< "$chromium_step" ||
      ! grep -Fq 'sudo apt-get install -y bubblewrap' <<< "$chromium_step" ||
      [[ "$(grep -Fc 'sudo apt-get' "$workflow")" != "$(grep -Fc 'sudo apt-get' <<< "$chromium_step")" ]]
    }; then
      echo 'Chromium system dependencies must remain inside the Linux test step.' >&2
      exit 1
    fi
  elif [[ "$workflow" == "$release_workflow" ]]; then
    desktop_job="$(sed -n '/^  legacy-desktop-candidates:/,/^  rpm-source:/p' "$workflow")"
    rpm_job="$(sed -n '/^  rpm-source:/,/^  publish-release:/p' "$workflow")"
    release_apt_count="$(grep -Fc 'sudo apt-get' "$workflow" || true)"
    rpm_apt_count="$(grep -Fc 'sudo apt-get' <<< "$rpm_job" || true)"
    desktop_apt_count="$(grep -Fc 'sudo apt-get' <<< "$desktop_job" || true)"
    if [[ "$release_apt_count" != "$((rpm_apt_count + desktop_apt_count))" ]] ||
      ! grep -Fq "inputs.runner_pool == 'private'" <<< "$desktop_job" ||
      ! grep -Fq '"group":"ng-shared-main-jit"' <<< "$desktop_job" ||
      ! grep -Fq "inputs.runner_pool == 'private'" <<< "$rpm_job" ||
      ! grep -Fq '"group":"ng-shared-main-jit"' <<< "$rpm_job" ||
      ! grep -Fq 'sudo apt-get install --yes --no-install-recommends rpm' <<< "$rpm_job"; then
      echo 'Release package installation must stay inside the explicitly routed private JIT RPM or desktop jobs.' >&2
      exit 1
    fi
  fi
done
grep -Fq 'packaging/scripts/require-release-readiness.sh' "$release_workflow"
grep -Fq "if: \${{ vars.CHAPTARRNG_MIGRATION_BRIDGE_ENABLED == 'true' && vars.CHAPTARRNG_RELEASE_READY == 'true' && vars.BOOKSHELFNG_RELEASE_READY == 'true' }}" "$release_workflow"
grep -Fq 'bash packaging/scripts/build-bookshelfng-deb-bridge.sh' "$release_workflow"
grep -Fq "if [[ \"\$LEGACY_BRIDGE_ENABLED\" == true ]]; then" "$release_workflow"
grep -Fq "gh release upload \"\$TAG\" \"\${release_files[@]}\" --clobber" "$release_workflow"
if grep -Fq 'publish-legacy-deb:' "$distribution_workflow"; then
  echo 'The Debian compatibility asset must be attached by the release job that owns the draft and contents:write permission.' >&2
  exit 1
fi

echo 'BookshelfNG Debian release-asset publication remains gated on release readiness.'
