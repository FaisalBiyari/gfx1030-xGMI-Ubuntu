#!/usr/bin/env bash
# Historical compatibility filename only. The original source remains in
# Git history (v1.0.0 through v1.3.0 and their subsequent archive commits).
# Do not retrieve or execute the historical installer for migration.
# See docs/LEGACY-MIGRATION.md for the maintained replacement workflow.
printf '%s\n' \
  'The historical all-in-one installer has been retired.' \
  'No build, installation, ACS, GRUB, systemd or reboot operation was performed.' \
  'Read docs/LEGACY-MIGRATION.md; use the current scripts and qualification guides.' >&2
exit 2
