#!/usr/bin/env bash
# claude plugin eval refuses a scaffold_script outside the case directory, so each case calls the shared one.
exec bash "$(dirname "$0")/../scaffold.sh"
