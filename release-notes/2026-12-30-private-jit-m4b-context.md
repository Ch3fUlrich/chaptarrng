---
category: fixed
audience: operators
area: release-infrastructure
action: none
breaking: false
---
The Linux x64 release workflow now downloads and verifies the pinned M4B test tool on the runner, then supplies the checked file to BuildKit as a local context. This removes the image build's dependency on BuildKit network access to the upstream release asset.
