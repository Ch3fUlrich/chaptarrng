---
category: security
audience: operators
area: dependency-security
action: none
breaking: false
---
The frontend build and StartOS candidate now use the patched minimatch release, and the UI no longer installs html-minifier-terser. The static entry page still emits its bundled scripts and styles from the existing template.
