#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
exec docker build -t devloop-runner:dev -f infra/runner/Dockerfile .
