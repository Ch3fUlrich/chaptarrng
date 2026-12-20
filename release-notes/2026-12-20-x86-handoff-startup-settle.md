---
category: fixed
audience: operators
area: validation
action: none
breaking: false
---
Linux x86 installed handoff validation now sets the predecessor startup timeout from its executable architecture and waits for startup health checks to settle before stopping and restarting it. This removes a startup race from the migration and rollback acceptance gate.
