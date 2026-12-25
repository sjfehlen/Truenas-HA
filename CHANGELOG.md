# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.14.0] - 2026-12-25

### Added
- **Panel** setting: show it in the sidebar (default), hide it from the sidebar but keep it
  reachable at `/truenas`, or turn it off (#11). Works together with **Admins only**.
- The integration's **Configure** dialog now has every setting the panel has, so nothing is
  out of reach with the panel turned off.

## [2.13.0] - 2026-12-25

### Added
- Back (browser, Android gesture) moves within the panel and closes dialogs first. A back
  arrow is shown away from Overview.
- After 5 minutes without a touch the panel returns to Overview, unless a form has unsaved
  changes.

### Fixed
- Disk health labels no longer overlap the reason below them; disk card values line up with
  their labels; phone switch buttons are taller.

## [2.12.0] - 2026-12-24

### Added
- Each problem (TrueNAS alerts above notice level, unhealthy or full pools, failed tasks,
  crashed apps, stopped services, disk health and temperature) is a repair under
  Settings > Repairs. Start, redeploy, run again, scrub or dismiss it from there, or ignore
  it until it clears.

## [2.11.0] - 2026-12-23

### Added
- Settings are edited in the panel (admins only), including new ones: pool fill and disk
  temperature warnings, which problems are sent to phones (updates can be added), apps
  stopped on purpose and how often TrueNAS is checked.
- "Why?" on a failed task shows its error and output (admins). Cron commands are removed.
- Container logs from an app's details (admins).
- Live CPU, memory and network use of apps.
- A dataset's snapshots can be listed and, by admins, deleted.
- UPS charge, runtime, load and power state under System.

### Changed
- A pool over its warning level now counts in the problems sensor and notifications.
- Tasks has Cron, Cloud, Rsync, Replication and Snapshots pages. A red dot marks a page
  with a failed task, and the tab opens there.
- The notice about entities that no longer exist shows only on Overview and settings.

### Fixed
- Reopening the panel keeps the page you were on inside Storage and System.

## [2.10.0] - 2026-12-23

### Added
- Tap an app's name or icon for its containers, ports, storage, network, links, TrueNAS
  notes (admins only) and what its pending update brings.
- App uptime. TrueNAS doesn't report it, so the integration tracks it from when it first
  sees an app running, and says "at least" when the real start is unknown.

## [2.9.0] - 2026-12-23

### Changed
- Five tabs instead of eight. Storage has Pools, Datasets, Disks and Shares; System has
  Host, Services and VMs. Settings is the icon in the top right. On phones the tabs sit
  along the bottom.
- Wide screens show lists as tables.
- Tasks that failed come first.

## [2.8.0] - 2026-12-23

### Added
- **Roll back** on each catalog app returns it to an earlier version. Data is not rolled back.
- SMB and NFS shares on the Storage tab, each with a button to turn it off or on.
- A **Disk health** tab with temperature and ZFS error counts for each disk, plus SMART
  results, bad sectors and SSD wear if you add your Scrutiny address under Configure.
  Disks moved here from Storage, and disk faults are flagged and notified.
- Cron jobs on the Tasks tab with their schedule, last result and **Run now**. Failures
  are flagged and notified like other tasks. Disabled jobs can't be run from here.
- A **Send problems to** setting under Configure pushes new problems to your phone, and
  clears them when they are fixed.
- Sensors for widgets: problems, updates, apps running, and each pool's usage.

## [2.7.0] - 2026-12-23

### Changed
- Datasets on the Storage tab are grouped under their parents in folders that open and
  close. Filtering opens the folders that have a match.
- Disabled services are hidden while stopped: those that don't start at boot, and those
  listed as off on purpose.

## [2.6.1] - 2026-12-23

### Fixed
- The Updates tile says what the update is, and opens the System tab for a TrueNAS
  update instead of an Apps list that doesn't show it.
- A TrueNAS version you skipped in Home Assistant is no longer counted.

## [2.6.0] - 2026-12-23

### Added
- Overview lists the apps with updates, each with an Update button. These apps are also
  outlined and sorted first on the Apps tab. Custom apps with newer images are included.
- Storage tab shows where each pool's space goes as a Sankey chart. Tap a dataset to
  drill into it.
- A **Services that are off on purpose** setting under Configure.

### Changed
- Stopped services are no longer presented as a fault unless they start at boot.

## [2.5.0] - 2026-12-23

### Changed
- Overview is now a health summary: problems and alerts, then counts of apps, updates,
  pools, tasks, VMs and services. Each opens its tab.
- Host stats, history graphs and power controls moved to a new System tab.
- The alert webhook moved to a new admin-only Settings tab.

## [2.4.0] - 2026-12-23

### Added
- Choose which datasets to monitor under the integration's **Configure** button. Datasets
  left out are hidden from the panel and their entities disabled, keeping their history.

## [2.3.0] - 2026-12-23

### Added
- Clear TrueNAS alerts from the panel.
- Info and notice alerts are bundled by alert type, with a Clear all button per type.

## [2.2.0] - 2026-12-23

### Added
- App logos on the panel's Apps tab, with the app's initial when there is none.
- An **Admins only** setting (integration Configure button), on by default. When off,
  everyone can use the panel; NAS reboot, shutdown and the webhook URL stay admin only.

## [2.1.0] - 2026-12-23

### Added
- A **TrueNAS** sidebar panel (admins only) with Overview, Storage, Apps, Tasks and
  Services & VMs tabs. It is mobile friendly, draws history graphs from Home Assistant
  statistics and rebuilds itself from what TrueNAS reports.
- Panel controls, each with a confirmation: apps (start, stop, restart, update), cloud
  sync, rsync, replication and snapshot tasks, dataset snapshots, pool scrubs, services,
  VMs, and NAS reboot/shutdown (hostname must be typed).
- A local-only webhook for TrueNAS alert services or your own scripts. It refreshes the
  data and fires a `truenas_webhook` event; it cannot run anything on the NAS.
- A repair that lists entities TrueNAS has not reported for 10 minutes and removes them
  after you confirm.

### Fixed
- New apps, datasets and other items now get entities without reloading the integration.
- Removed items now become unavailable instead of keeping their last value.
- The dataset snapshot service and rsync abort service called API methods that do not
  exist in TrueNAS 25.10.

## [2.0.19] - 2026-12-14

### Fixed
- The system update entity suggested the invalid entity ID `update.truenas_system_`
  (rejected from Home Assistant 2027.2). Empty name parts are now left out. Entities that
  are already registered keep their IDs.
- Removed the deprecated `CONNECTION_CLASS` / `CONN_CLASS_LOCAL_POLL` from the config flow
  (removed in Home Assistant 2027.5).
- Device info no longer uses the deprecated `via_device` (removed in Home Assistant 2027.8),
  `default_name`, `default_model` and `default_manufacturer` (removed in 2027.9).
- Reconfigure no longer reloads the integration twice: the update listener was removed
  because the reconfigure flow already reloads.

### Changed
- The minimum Home Assistant version is now 2026.8, the first with `via_device_id`.

## [2.0.18] - 2026-10-16

### Fixed
- SSL verification failed with `unable to get local issuer certificate` when the TrueNAS
  certificate comes from a public CA (for example a reverse proxy with a Let's Encrypt
  certificate), because the SSL context never loaded the system CA certificates. It now
  loads them when "Verify SSL" is on (#3).
- The SSL context is now built on the first connect instead of in `TrueNASAPI.__init__`,
  and the coordinator runs `connect()` in an executor thread, so loading CA certificates
  from disk does not block the Home Assistant event loop.

## [2.0.17] - 2026-10-16

### Fixed
- System update check now uses `update.status`. TrueNAS 25.10 no longer has
  `update.check_available`, so the system update entity (`update.truenas_system`, "System")
  always reported no update and logged `Method does not exist` on every check.
- A successful API answer that contains an `error: null` field (as `update.status` does) was
  treated as an error response, which raised a `TypeError` in `query()`, dropped the
  connection and left the integration stuck in setup retry. Only a non-empty `error` is
  treated as an error now.

### Removed
- The Install button on the TrueNAS system update entity. It called `update.update`, which
  in TrueNAS 25.10 only changes update settings (it no longer installs anything). The
  entity is now report-only. App update entities are unchanged.

## [2.0.16] - 2026-08-31

### Added
- Rsync task sensor now exposes `state`, `time_started`, `job_percent`, and `job_description`
  attributes (previously only `time_finished` was surfaced), so a task's last-run result
  (`SUCCESS`/`FAILED`/`RUNNING`/`PENDING`) is visible in HA instead of only its last-finished
  timestamp. Mirrors the replication sensor's existing attribute set.

## [2.0.0] - 2026-02-02

### Added
- Comprehensive documentation for TrueNAS SCALE v25.10.2 API specifications
- API Migration Guide documenting API changes and usage
- Installation Guide with detailed setup instructions
- API Quick Reference for developers
- Enhanced API client documentation with method descriptions
- Support documentation for all TrueNAS v25.10.2 API endpoints

### Changed
- Updated manifest version to 2.0.0
- Enhanced API.py with comprehensive documentation
- Improved inline documentation throughout codebase
- Updated README with v25.10.2 API compatibility information

### Documented
- system.info - System information endpoint
- interface.query - Network interface queries
- disk.query - Disk information queries
- pool.query - Storage pool queries
- pool.dataset.query - Dataset queries
- virt.instance.query - Virtual machine queries
- app.query - Application queries
- service.query - Service status queries
- cloudsync.query - Cloud sync task queries
- replication.query - Replication task queries
- pool.snapshottask.query - Snapshot task queries
- update.check_available - Update availability checks
- core.get_jobs - Job status queries
- reporting.netdata_get_data - Performance metrics
- disk.temperature_alerts - Disk temperature data
- boot.get_state - Boot pool state

### Technical
- Maintained backward compatibility with previous versions
- Preserved existing functionality
- Enhanced error handling documentation
- Updated WebSocket connection documentation
- Documented JSON-RPC 2.0 protocol usage

### Documentation Structure
- README.md - Main integration documentation
- INSTALLATION.md - Detailed installation guide
- API_MIGRATION_GUIDE.md - API changes and migration information
- API_QUICK_REFERENCE.md - Quick API reference card
- CHANGELOG.md - This file

### Migration Notes
- No breaking changes to existing functionality
- All existing sensors continue to work
- API compatibility maintained
- Configuration remains unchanged
- Direct upgrade from previous versions supported

## [1.x.x] - Previous Versions

See original repository for historical changelog:
https://github.com/tomaae/homeassistant-truenas

---

## Version History

### Understanding Version Numbers

This project follows Semantic Versioning:
- **MAJOR** version: Incompatible API changes
- **MINOR** version: Backwards-compatible functionality additions
- **PATCH** version: Backwards-compatible bug fixes

### Upgrade Path

From any 1.x version to 2.0.0:
1. Backup your Home Assistant configuration
2. Update the integration via HACS or manually
3. Restart Home Assistant
4. Verify all sensors are working
5. Review new documentation for enhanced features

### API Compatibility Matrix

| Integration Version | TrueNAS SCALE Version | Status |
|-------------------|---------------------|---------|
| 2.0.0 | 25.10.2 | ✅ Fully Tested |
| 2.0.0 | 25.04.x | ✅ Compatible |
| 2.0.0 | 24.10.x | ✅ Compatible |
| 2.0.0 | 24.04.x | ✅ Compatible |
| 2.0.0 | 23.10.x | ✅ Compatible |
| 2.0.0 | 22.12.x | ✅ Compatible |
| 2.0.0 | 22.02.x | ✅ Compatible |
| 1.x.x | 22.02+ | ✅ Compatible |

### Known Issues

None at this time.

### Future Plans

- Extended sensor coverage for additional TrueNAS features
- Enhanced update entity capabilities
- Additional service controls
- Performance optimizations
- Expanded documentation with examples

### Contributing

Contributions are welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add/update documentation
5. Submit a pull request

### Support

For support:
- Check documentation in this repository
- Review troubleshooting guides
- Submit issues on GitHub
- Ask in Home Assistant community forums

### Credits

- Original integration: [@tomaae](https://github.com/tomaae)
- TrueNAS SCALE v25.10.2 API update: February 2026
- Contributors: See GitHub repository

### License

This project maintains the original license from the base integration.

---

*Last Updated: February 2, 2026*
