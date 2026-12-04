# Changelog

HCITools was called **AHVTools** before version 2.0.0; entries below 2.0.0 use that name.

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.0.0] - 2026-12-04

### Changed
- **Renamed from AHVTools to HCITools**, so the project name contains no vendor trademarks. This covers the command (`hcitools`), the Python package, the executables (`HCITools-*`), the export file names (`HCITools_*`), the environment variables (`HCITOOLS_*`), the settings folder (`~/.hcitools`, `%APPDATA%\HCITools`), the credential-store entries and new password tokens (`_HCIPWD`), and the repository (`maliknir/hcitools`).

### Compatibility
- Everything from 1.x keeps working:
  - the `ahvtools` command (it prints a one-line rename notice)
  - `AHVTOOLS_*` environment variables (`HCITOOLS_*` wins if both are set)
  - the old settings folder, which is copied to the new location once on first run
  - credentials saved under the old name
  - `_AHVPWD1:` / `_AHVPWD2:` tokens
  - links to the old GitHub URL, which redirect

## [1.2.2] - 2026-12-04

### Added
- Prominent "unofficial, not supported by Nutanix, as is / use at your own risk" notice in the README, CLI help and `--version`, the GUI (connect dialog, help, status bar), the HTML report, and the Excel `vMetaData` sheet.
- Community files: `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1), pull-request template, this changelog.
- CI on every push and pull request: tests on Linux and Windows, pyflakes, REUSE compliance.
- CycloneDX SBOM (`AHVTools-sbom.cdx.json`) attached to every release.
- OpenSSF Scorecard workflow and badge; CodeQL static analysis (Python and workflows).
- Releases include the signed Sigstore provenance bundle of each executable (`*.sigstore.json`) for offline verification.
- SPDX license headers on all source files; the repository is REUSE 3.x compliant.

## [1.2.1] - 2026-12-03

### Fixed
- vHealth "Old snapshot" findings showed `Recovery point ''` for unnamed (policy-created) recovery points. Findings are now grouped per VM and list each snapshot by name or creation time, plus its full ID.

## [1.2.0] - 2026-12-03

### Added
- vSnapshot: snapshot type (EC recovery point / PD snapshot / VM snapshot), protection domain or policy, **reclaimable space** and size for PD snapshots, and VMs per snapshot.
- vProtection lists protection domains with their snapshot exclusive usage.
- vSubnet: *Networking* column (Basic / Advanced - Flow Virtual Networking), with VPC names resolved.
- Prism Element data collected from Prism Central, through the PC proxy or the cluster VIP: `-NoPE`, `-PEProxyOnly`.
- Redacted diagnostics for bug reports (`-Diagnostics`, GUI export).

### Fixed
- vSnapshot VM name empty when v4 list responses omit `vmRecoveryPoints`.
- vContainer showed 0 VMs when VM payloads lack container IDs.
- PD-protected and category-protected VMs were reported as unprotected.

## [1.1.0] - 2026-12-03

### Added
- OS credential store (`ahvtools cred`), DPAPI-protected `encrypt` tokens on Windows.
- GUI: remember credentials, HTTPS-only remote mode (`-AllowRemote`), security headers, DNS-rebinding guard.
- Build pipeline: SHA-pinned actions, hash-locked dependencies, build provenance attestations, `SHA256SUMS`, Dependabot.

### Changed
- Warnings for plain-text `-p` / `-apikey`.

### Security
- Excel/CSV exports neutralise formula injection; `merge` never re-creates formulas.
- GUI export temp files are always deleted.
- TLS certificates are verified by default (`-NoVerifySSL` to opt out, `-CACert` for internal CAs).

## 1.0.0 - 2026-12-03 (not published as a release)

### Added
- First release: RVTools-style tabs for Nutanix AHV via Prism Central v4 (v3 fallback) or Prism Element v2. Includes a GUI, an RVTools-compatible CLI, xlsx/csv/html/json exports, vHealth, merge, encrypt, sendmail, and a mock Prism Central.

[Unreleased]: https://github.com/maliknir/hcitools/compare/v2.0.0...HEAD
[2.0.0]: https://github.com/maliknir/hcitools/compare/v1.2.2...v2.0.0
[1.2.2]: https://github.com/maliknir/hcitools/compare/v1.2.1...v1.2.2
[1.2.1]: https://github.com/maliknir/hcitools/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/maliknir/hcitools/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/maliknir/hcitools/releases/tag/v1.1.0
