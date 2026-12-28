# RetailOS changelog

## Repository consolidation

- Retired the superseded root application and container setup from the current tree. Historical documentation and the commit history preserve the original implementation and attribution.
- [Removal manifest and publication plan](docs/development/STAGE_P2.md)

## 2.1.0-rc.2

- Fresh Standalone and Master accounts require a locally provisioned owner setup verifier. Fresh Stores use Master-issued enrollment and create their own local credentials over the verified desktop setup flow.
- The Windows Preview installer offers opt-in desktop shortcuts and launch on completion. Silent installs keep both options off by default.
- Added the RetailOS navy-and-teal connected R logo to the desktop and installer, refreshed the README, and removed unused template icons.
- [Stage P release status and evidence](docs/development/STAGE_P.md)

## 2.1.0-rc.1

- Added Windows Preview builds with independent Standalone, Master and Store workspace profiles. This version is the qualified fallback.
- [Installer and acceptance evidence](docs/development/STAGE_R.md)

## 2.0.0

- Released the standalone Windows retail application.
- [Stable release record](docs/development/WINDOWS_RELEASE.md)
