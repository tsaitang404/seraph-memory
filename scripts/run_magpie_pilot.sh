#!/bin/sh
# Use only disposable home/configuration, and no host networking.
set -eu
cd "$(dirname "$0")/.."
LAB_ROOT="$PWD"
LAB_HOME="$(mktemp -d "${TMPDIR:?Scratch directory required}/seraph-magpie-pilot.XXXXXX")"
export LAB_ROOT LAB_HOME
trap 'rm -rf -- "$LAB_HOME"' EXIT
unshare -Urn sh -c '
  set -eu
  ip link set lo up
  exec bwrap --unshare-pid --die-with-parent --clearenv \
    --ro-bind /usr /usr --ro-bind /lib /lib --ro-bind /lib64 /lib64 \
    --dev /dev --proc /proc --tmpfs /tmp --dir /home \
    --bind "$LAB_HOME" /home/lab --ro-bind "$LAB_ROOT" /work \
    --chdir /home/lab --setenv HOME /home/lab --setenv TMPDIR /tmp \
    --setenv PYTHONPATH /work --setenv PYTHONDONTWRITEBYTECODE 1 \
    --setenv PATH /usr/bin /usr/bin/python /work/scripts/probe_magpie_pilot.py
'
