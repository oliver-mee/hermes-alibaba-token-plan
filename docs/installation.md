# Installation ownership, migration and rollback

Token Plan v2.0.0 ships two self-contained native packages: chat
(`alibaba-token-plan-provider`) and media (`alibaba-token-plan-media`). A release
pack pins both to the same full Git commit. Media registers all four native
backend families, while provider selection remains explicit.

## Planned move of chat into Hermes core

The bundled chat replacement is being prepared; no qualifying Hermes release
is designated yet. Keep the released standalone chat component installed.
The [staged core-chat migration guide](core-chat-migration.md) describes the
release gate, chat-only removal and rollback. Media remains a separate component.

## Upgrading from 1.x

Version 2.0.0 is a major release because installation now coordinates chat and
native media rather than distributing chat alone. Chat provider names, aliases,
endpoints and credential namespaces remain compatible; no credential rename is
required. Native media requires Hermes v0.22.0+, while older supported Hermes
versions can retain chat through the tagged-source shell installer.

Review the installation owner, preserve configuration and backups, and follow
the migration steps below before replacing a 1.x installation. Native pack
consent enables both components; an existing chat credential can make media
available to Hermes's backend fallback. Set explicit media providers or disable
`alibaba-token-plan-media` to retain chat-only use.

## Choose an installation owner

Use the native Hermes pack on Hermes v0.22.0+. Inspect the downloaded release
asset with `hermes plugins pack show ./hermes-pack.yaml`; installation is
interactive and preserves normal per-component consent. Do not pipe an install
command through a heredoc or assume a non-interactive confirmation flag exists.

After pack confirmation, Hermes enables its components. With no configured
media provider, Hermes's native fallback may select an enabled available backend,
including Token Plan using an existing chat credential. Configure each intended
provider explicitly before invoking media tools, or disable the combined media
plugin to retain chat only. No generation is submitted during installation.

Native installation does not run this repository's shell installer. Each catalog
entry selects its own subdirectory. Hermes owns installation metadata, dependency
preparation, updates and removal. Use the native package names shown by
`hermes plugins list` for those commands. A reviewed catalog update becomes
available only after the upstream catalog SHA-bump PR is merged.

The tagged-source `./install.sh` is an alternative for legacy chat installations.
It installs both components' files as one transaction, retaining backup copies.
It does not install Python dependencies or enable/select providers. Older Hermes
can use chat while leaving media disabled. Do not use it to overwrite native
package-manager installations.

## Moving a shell installation to the native pack

1. Stop test sessions using the affected plugins. Record the enabled-plugin list
   and selected provider settings; preserve a copy of the configuration locally.
2. From the tagged checkout run `python3 scripts/check-native-install.py`. It
   reads only installation paths and ownership metadata, never credentials.
3. If an older shell installation is reported, use that installation's matching
   tagged `./install.sh --uninstall`. Inspect its recovery copies before proceeding.
   Back up preview media directories separately, then disable and move them outside
   the plugins discovery directory. Never delete unknown or modified directories.
4. Rerun the preflight. If it reports ambiguous, symlinked or unmanaged paths,
   resolve those explicitly; do not modify Hermes's install ledger by hand.
5. Review and install the release pack. Hermes enables its installed components
   after the pack confirmation; preserve unrelated enabled entries. Use the existing provider names in the
   native configuration examples. Remove obsolete preview plugin IDs only after
   recording the previous configuration.
6. Verify one chat registration per provider and one media plugin, then exercise
   the normal native dispatch paths. Installing or discovering does not establish
   live entitlement.

The chat plugin also refuses simultaneous native and category-directory copies,
so an overlooked duplicate fails with a migration diagnostic instead of silently
replacing another profile. The media package carries its catalogue and does not
need an installed chat sibling.

## Partial installs and recovery

A native pack fans out to ordinary pinned installs and is **not atomic**. If its
second component fails, its first may remain installed. Leave provider settings
unchanged, inspect `hermes plugins list`, then repair or remove that component
through Hermes. Reinstall the intended exact pin after resolving the failure;
never repeat a paid generation request to test installation.

For a failed shell install, the installer rolls back paths already replaced and
retains recovery copies. Inspect the reported backups before restoring anything.
To return to the old shell distribution after native migration, remove the native
components through Hermes, confirm their active paths are gone, then reinstall
from the previous tag or restore the preserved regular-file copies to their
original locations. Restore the recorded enabled-plugin configuration separately.
Never move a live native-managed directory behind Hermes's back.

Neither uninstall path removes the operator's credentials or changes the chosen
chat, image, video, TTS or STT provider. Preserve a recoverable copy of customised
plugin files before any removal.

## Upgrading a release-pack install

Download `hermes-pack.yaml` from the [release](https://github.com/oliver-mee/hermes-alibaba-token-plan/releases)
you want, then run these commands in an interactive terminal:

```sh
hermes plugins pack show ./hermes-pack.yaml
hermes plugins pack install --force ./hermes-pack.yaml
```

The pack pins chat and media to the same commit and enables both components.
If you intentionally keep one disabled, use the exact-ref install command
below instead. The pack is not atomic; see [Partial installs and recovery](#partial-installs-and-recovery)
if one component fails.

Some Hermes versions report `provenance drift` for `alibaba-token-plan-provider`.
This is a [known Hermes updater bug](https://github.com/NousResearch/hermes-agent/issues/126910):
a native subdirectory install does not include `.git`, and reinstalling the same
release won't clear the warning. Use the next release pack to upgrade, not the
reinstall suggestion. For media, a named `hermes plugins update alibaba-token-plan-media`
switches to the reviewed catalog pin, which may be older than the release pack
or include fewer media backends.

To replace one component at an exact release commit without requesting a new
enable, use `hermes plugins install --force --ref <full-sha> --no-enable <owner/repo/subdir>`.
An already-enabled component stays enabled; disable it first if you need it to
remain disabled after replacement.
