---
category: fixed
audience: operators
area: release-infrastructure
action: none
breaking: false
---
The pinned M4B tool is downloaded and checksum verified on the runner, then supplied to BuildKit as a local named context for the standard image, the tool-enabled test image, and the installed BookshelfNG handoff. This avoids relying on BuildKit network access to fetch the upstream release asset during private JIT builds.

The source scan now records a path-specific, expiring exception for the remote `ADD` fallback in the three Dockerfiles. Each fallback remains protected by the locked SHA-256 check, while scanner findings outside those paths continue to fail the release gate.
