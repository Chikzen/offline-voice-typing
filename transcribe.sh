#!/bin/sh
# Voice message file -> text, fully offline. See transcribe_file.py.
# Resolve file names before changing directory, so relative paths still work.
for a in "$@"; do
    case "$a" in
        --*) set -- "$@" "$a" ;;
        *) set -- "$@" "$(realpath -- "$a")" ;;
    esac
    shift
done
cd "$(dirname "$(realpath -- "$0")")" || exit 1
exec venv/bin/python transcribe_file.py "$@"
