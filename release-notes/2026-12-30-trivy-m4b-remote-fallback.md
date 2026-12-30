---
category: fixed
audience: operators
area: release-infrastructure
action: none
breaking: false
---
Private image builds use a runner-verified M4B context. Trivy now scopes the remote fallback exception to the three M4B Dockerfiles, where the locked SHA-256 is checked before use.
