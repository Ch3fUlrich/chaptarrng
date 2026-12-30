---
category: fixed
audience: operators
area: release-infrastructure
action: none
breaking: false
---
The Linux x64 release workflow now initializes a local Buildx builder before building the tool-enabled M4B test image, allowing the BuildKit check to run on private JIT runners.
