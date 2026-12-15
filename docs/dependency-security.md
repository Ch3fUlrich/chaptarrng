# Dependency security

ChaptarrNG tracks frontend and .NET dependencies in their lock and central
version files. Run the audits after dependency restore so results cover the
versions that CI and release builds will consume:

```sh
yarn audit
dotnet list src/Chaptarr.sln package --vulnerable --include-transitive
```

CI also runs Trivy dependency and secret scans and Semgrep Community Edition.
GitHub's free CodeQL default setup scans supported languages in this public
repository. `yarn audit` checks
the frontend build and lint dependency tree; the .NET command checks resolved
packages across the solution's target frameworks.

## December 10, 2026 .NET servicing

The December .NET security advisory
[GHSA-jhxf-6qff-p2jg / CVE-2026-128145](https://github.com/advisories/GHSA-jhxf-6qff-p2jg)
rates high severity: crafted JSON or CBOR validation can consume excessive CPU.
The repository audit found transitive `Microsoft.Bcl.Cryptography` 10.0.2 in
the Windows application dependency graph. The fix moves the .NET 11 SDK/runtime
to 11.0.101/11.0.1, pins the affected 10.x package to 10.0.16 with central
transitive pinning, refreshes NuGet locks, and updates the Docker and custom
Linux x86/FreeBSD standalone runtime inputs. Self-contained archives carry the
runtime, so those target packs must be rebuilt from the patched source before
they can be distributed.

After restoring with SDK 11.0.101, `dotnet list src/Chaptarr.sln package
--vulnerable --include-transitive` reported no vulnerable packages. This is
source dependency evidence; hosted image scans, produced archive inspection,
and already-installed deployments are separate evidence.

The solution does not include the standalone Console and MatchBench projects.
Their lockfiles are audited separately; both Console lock contexts (portable
and Windows `win-x64`) now restore in locked mode, and MatchBench reports no
vulnerable packages. The Windows archive gate exposed the stale Windows
Console lock during this review, so keep these standalone locks in the runtime
servicing update set.

The first Yarn audit reported six moderate advisories, no high or critical
ones. Three affected `css-what` in Webpack's `html-webpack-plugin` error
rendering chain. The subsequently published
[GHSA-4x64-245j-54h4 / CVE-2026-141401](https://github.com/advisories/GHSA-4x64-245j-54h4)
is fixed by `css-what` 8.1.0. Although 8.1.0 is ESM-only and the consumer
chain is CommonJS, the repository's pinned Node 26 supports that interop; the
resolved `css-select` and `pretty-error` path and production frontend build
were verified after adding the Yarn resolution. A fresh audit no longer
reports `css-what` findings.

The last whole-package Lodash import now imports `lodash/debounce` directly.
Removing the unused Babel Lodash transform removes its legacy `glob@7.2.3`
dependency and the scanner exception for
[GHSA-c6wh-w8c3-cv3g / CVE-2026-144291](https://github.com/advisories/GHSA-c6wh-w8c3-cv3g).
The remaining Glob dependencies resolve to the patched `glob@14.0.6`.

At the start of this review on December 10, 2026, GitHub reported zero open
Dependabot and code-scanning alerts. The `css-what` advisory was published
after that snapshot and created Dependabot alert #2021; this branch now carries
the patched resolution. CodeQL default setup scans Actions, C#,
JavaScript/TypeScript, Python, and Ruby. Hosted alert counts do not replace
local advisory audits: the .NET finding was present locally before an alert
appeared in GitHub. Secret scanning and its free public-repo push protection
are enabled to prevent supported credentials from entering new commits.

## Frontend parser depth limit

GitHub withdrew
[GHSA-vfj7-8cjw-p6xm](https://github.com/advisories/GHSA-vfj7-8cjw-p6xm) on
October 23, 2026, stating that it was not practically exploitable. ChaptarrNG
keeps a local MIT-licensed copy of `braces` 3.0.3 at
`patches/braces`, resolved through `package.json`. Its parser rejects nested
brace and parenthesis input beyond 256 levels before building a deeply nested
AST as defense in depth. The package is used by frontend build tooling; the
change does not alter the Chaptarr application runtime. The withdrawn advisory
is not an open vulnerability finding.

`patches/braces/PATCH.md` records the exact local modification. Revisit the
local bound if the package changes or its callers change, then regenerate
`yarn.lock` and rerun the full audit and frontend build.

## .NET cryptography package

The solution centrally pins `System.Security.Cryptography.Pkcs` to `11.0.1`
in `src/Directory.Packages.props`. That is the current .NET 11 patch for
[GHSA-846f-f764-76mx](https://github.com/advisories/GHSA-846f-f764-76mx) and
[GHSA-2fmv-rv2c-59x7](https://github.com/advisories/GHSA-2fmv-rv2c-59x7).
Keep the central pin current when updating packages that bring Pkcs
transitively, and verify all target frameworks after restoring the solution.


## Frontend glob matching — November 6, 2026

The modern minimatch consumers resolve to 11.0.1 for
[GHSA-g3hv-75wg-m249](https://github.com/advisories/GHSA-g3hv-75wg-m249).
Legacy callable-API consumers retain explicit 3.1.4 or 5.x resolutions.
`filelist` needs its exception before the general resolution.
Verify the actual installed graph as well as the lockfile. A
successful install alone does not establish that every intended override applied.
The production frontend build, all 193 CJS tests, TypeScript checks and focused
application lint pass against the resolved graph. No minimatch 7–10 remains.


## Picomatch ReDoS — November 17, 2026

Both JavaScript lockfiles resolve Picomatch to the integrity-pinned
`@ryotsu/picomatch@4.0.7-a` fork for
[CVE-2026-112366](https://github.com/advisories/GHSA-fc5q-39xc-vjpf).
The package has no runtime dependencies or install scripts. The reviewed
parser restricts a repeated wildcard branch to a single equivalent match
or treats it literally if it cannot safely simplify it. The frontend's Yarn
Classic lockfile describes the dependency by its alias, so Trivy attributes
the fork to upstream Picomatch. The scanner exception applies only to that
alias and exact version in `yarn.lock`. Remove the overrides and scanner
exception together after validating a compatible upstream fix.

The Docker builders also replace the separate copy bundled inside npm
12.2.2 with the same verified tarball. Their browser stages inherit that
installation so installing Chromium cannot restore the bundled copy.

## Dependency audit — November 13, 2026

The current `yarn.lock` audit reported zero informational, low, moderate, high,
or critical advisories across 1,571 dependencies. A restore followed by
`dotnet list src/Chaptarr.sln package --vulnerable --include-transitive` also
reported no vulnerable .NET packages. These checks used the current public
advisory data; rerun them after dependency changes and review Trivy's exact-head
filesystem and image scans before release.
