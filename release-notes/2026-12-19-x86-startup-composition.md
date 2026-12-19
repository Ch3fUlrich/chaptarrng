---
category: fixed
audience: users, operators
area: migration
action: none
breaking: false
---
Linux x86 migration startup now processes its startup event after database initialization, preventing dependency-resolution failures from blocking health checks and recovery after a failed migration.
