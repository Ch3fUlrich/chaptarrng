[ChaptarrNG](../README.md) / [Guides](README.md) / Development and reporting

# Development and reporting

- [Building from Source](#building-from-source)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [Bug Reports & Features](#bug-reports--features)
- [Acknowledgments](#acknowledgments)
- [Disclaimer](#disclaimer)
- [AI Development Disclosure](#ai-development-disclosure)
- [License](#license)
- [Security scanning](#security-scanning)

## Building from Source
Building from source requires the .NET 11 SDK, Node.js, and Yarn. When running ChaptarrNG natively, install FFmpeg for your operating system and make sure both `ffmpeg` and `ffprobe` are available on the `PATH` used to start the application. Normal source builds do not bundle them automatically; the ChaptarrNG Docker image already includes them.

**Linux / macOS:**
```bash
# Clone the repository
git clone https://github.com/snapetech-org/chaptarrng.git
cd chaptarrng

# Build the backend
dotnet publish src/NzbDrone.Console/Chaptarr.Console.csproj -c Release -f net11.0 -o _output/publish

# Build the frontend
yarn install
yarn build
cp -r _output/UI _output/publish/UI

# Run ChaptarrNG
dotnet _output/publish/Chaptarr.dll
```

**Windows (Command Prompt):**
```cmd
:: Clone the repository
git clone https://github.com/snapetech-org/chaptarrng.git
cd chaptarrng

:: Build the backend
dotnet publish src/NzbDrone.Console/Chaptarr.Console.csproj -c Release -f net11.0 -o _output/publish

:: Build the frontend
yarn install
yarn build
xcopy _output\UI _output\publish\UI /E /I

:: Run ChaptarrNG
dotnet _output/publish/Chaptarr.Console.dll
```

Note: the inherited assembly is named `Chaptarr.dll` on Linux/macOS and `Chaptarr.Console.dll` on Windows.

## Documentation
- [Documentation index](../docs/README.md): migration, features, operations, and development guides
- [OpenID Connect setup, account admission, and recovery](../docs/oidc-authentication.md) · [shared provider catalog](https://github.com/snapetech-org/seerrng/blob/main/docs/maintainers/oidc-provider-catalog.md) · [implementation contract](https://github.com/snapetech-org/seerrng/blob/main/docs/maintainers/oidc-cross-project-template.md)
- [Setup experience contract](../docs/development/setup-experience-contract.md): evolve Quickstart in place for ChaptarrNG's ebook and audiobook workflow
- [UI localization roadmap](../docs/localization-roadmap.md): current locale order, translated high-use strings, and remaining catalog work

- Default ChaptarrNG web UI: http://localhost:8789
- Default username/password: Set on first launch
- [Fork changes and capabilities](../docs/FORK_FEATURES.md): feature overview and links to detailed setup and API references
- [Import-list preview and history](../docs/IMPORT_LIST_SYNC.md): dry-run behavior, saved sync outcomes, retention, and refresh settings
- [External library integrations](../docs/EXTERNAL_LIBRARY_INTEGRATIONS.md): setup and synchronization boundaries for AudioBookShelf, Calibre, Grimmory, and Emby/Jellyfin
- [MQTT Gateway](../docs/MQTT_GATEWAY.md): broker settings, Home Assistant discovery, snapshots, events, and canonical webhook requests
- [Prometheus metrics](../docs/PROMETHEUS_METRICS.md): listener configuration, scrape setup, metric names, and network exposure
- [Optional diagnostics](../docs/OPTIONAL_DIAGNOSTICS.md): explicit opt-in, aggregate event counts, and privacy boundaries
- [Build and test workflow](../.github/workflows/build.yml) lists the native validation jobs and platform requirements.
- [Changelog](../CHANGELOG.md): release-by-release changes shipped by the fork
- [SeerrNG book backend guide](https://github.com/snapetech-org/seerrng/blob/main/docs/using-seerr/bookshelf-backend.md): setup and request lifecycle
- [SeerrNG integration contract](../docs/SEERRNG_INTEGRATION.md): capabilities, service-key setup, and integration smoke test
- [API identity and lifecycle](../docs/API_IDENTITY_AND_LIFECYCLE.md): compatibility details for maintainers

## Contributing

ChaptarrNG is a community project, and we welcome contributions! Please see [CONTRIBUTING.md](../CONTRIBUTING.md) for guidelines.

## Bug Reports & Features

Found a bug or have a feature request? Open an issue on GitHub with the steps
to reproduce it, the expected behavior, and your environment details. See
[Reporting issues](../docs/REPORTING_ISSUES.md) for useful log excerpts and
privacy guidance before attaching logs.

## Acknowledgments

ChaptarrNG is a fork of [Chaptarr](https://github.com/Chaptarr/chaptarr), which is itself an independent fork of [Readarr](https://github.com/Readarr/Readarr), from the [Servarr](https://wiki.servarr.com/) project family. This project builds on work by Chaptarr, Readarr, and the Servarr contributors to Readarr, Sonarr, Radarr, Lidarr, and Prowlarr. Thank you.

Audiobook conversion is powered by [m4b-tool](https://github.com/sandreas/m4b-tool) (by sandreas), which builds on [FFmpeg](https://ffmpeg.org/) and [mp4v2](https://github.com/enzo1982/mp4v2). These are bundled in the ChaptarrNG Docker image under their respective licenses.

See [COPYRIGHT.md](../COPYRIGHT.md) for full attribution and copyright details.

## Disclaimer

ChaptarrNG is independently maintained. It is **not affiliated with, endorsed by, or supported by** the Servarr team or the Readarr, Sonarr, Radarr, Lidarr, or Prowlarr projects — please don't send ChaptarrNG support requests their way.

ChaptarrNG is provided under the GNU GPL v3 with no warranty (see the [License](#license) section below).

## AI Development Disclosure

ChaptarrNG is developed and maintained with the assistance of AI tools.

## License

- [GNU GPL v3](https://www.gnu.org/licenses/gpl.html)
- Copyright © 2026 Snapetech and SeerrNG contributors for fork-specific changes
- Portions copyright © 2010–2026 the Servarr team and contributors

See the [LICENSE](../LICENSE) file for the full license text and [COPYRIGHT.md](../COPYRIGHT.md) for attribution details.

## Security scanning

Run `scripts/security-scan-local.sh` for local Semgrep Community Edition and Trivy scans. The trusted Security gate runs on pull requests targeting `main` and pushes to `main`, scanning source and rebuilt product/build/test image inputs. Manual Semgrep and Trivy workflows run from `main` and default to public GitHub-hosted runners. GitHub's free CodeQL default setup scans supported languages in this public repository. See `docs/security-scanning.md` for workflow details. Run `scripts/install-security-hooks.sh` once to enable the staged Semgrep pre-commit hook.

[All guides](README.md) · [Back to ChaptarrNG](../README.md)
