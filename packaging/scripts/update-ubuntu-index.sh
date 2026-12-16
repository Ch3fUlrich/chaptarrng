#!/bin/sh
# Keep the base image's configured sources unless the archive is out of sync.
# APT must validate every index before installing or upgrading any packages.
set -eu

if apt-get --error-on=any update; then
    exit 0
fi

sources=/etc/apt/sources.list.d/ubuntu.sources
grep -Eq '^URIs: https?://archive\.ubuntu\.com/ubuntu/?$' "$sources" || exit 1
echo "Retrying Ubuntu archive indexes via the Azure mirror" >&2
sed -Ei 's|^URIs: https?://archive\.ubuntu\.com/ubuntu/?$|URIs: https://azure.archive.ubuntu.com/ubuntu/|' "$sources"
exec apt-get --error-on=any update
