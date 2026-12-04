# Security policy

AHVTools handles Prism credentials and produces inventory exports, so security reports are very welcome.

## Reporting a vulnerability

Please **do not open a public issue**. Report privately through
[GitHub Security Advisories](https://github.com/maliknir/ahvtools/security/advisories/new)
with steps to reproduce and the affected version (`AHVTools --version`).

You can expect an acknowledgement within a few days. Fixes are released as a new version, with a note in the release.

## Supported versions

Only the latest release receives fixes.

## Verifying downloads

Every release executable has a signed build-provenance attestation (also attached as `<file>.sigstore.json`), a `SHA256SUMS` entry, and the release includes a CycloneDX SBOM (`AHVTools-sbom.cdx.json`):

```bash
gh attestation verify AHVTools-windows-x64.exe --repo maliknir/ahvtools
```

See the *Security* section of the README for how credentials, TLS and exports are handled.
