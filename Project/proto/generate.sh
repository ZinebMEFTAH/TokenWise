#!/usr/bin/env bash
# Generates the Python code of cache.proto for the two services that use it.
# Needs:  pip install grpcio-tools==1.86.1
#
# Usage:  Project/proto/generate.sh
set -euo pipefail
cd "$(dirname "$0")"

for service in cache-service gateway; do
  python3 -m grpc_tools.protoc -I . --python_out="../$service" --grpc_python_out="../$service" cache.proto
done
