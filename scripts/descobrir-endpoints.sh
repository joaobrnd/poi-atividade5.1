#!/usr/bin/env bash
# Lista as rotas (metodo + caminho + parametros) de cada aplicacao a partir do
# OpenAPI do FastAPI, para conferir/ajustar loadtest/apps.js.
# Uso: ./scripts/descobrir-endpoints.sh [host]   (padrao: localhost, NodePorts)
HOST=${1:-localhost}
for par in cpu:30001 memory:30002 io:30003; do
  app=${par%%:*}; porta=${par##*:}
  echo "=== $app  (http://$HOST:$porta/docs)"
  curl -s "http://$HOST:$porta/openapi.json" | python3 -c '
import json, sys
spec = json.load(sys.stdin)
for path, ops in spec.get("paths", {}).items():
    for metodo, op in ops.items():
        params = [p["name"] + ("*" if p.get("required") else "") for p in op.get("parameters", [])]
        corpo = ""
        rb = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
        if rb:
            ref = rb.get("$ref", "").split("/")[-1]
            props = spec.get("components", {}).get("schemas", {}).get(ref, {}).get("properties", {})
            corpo = " corpo=" + ",".join(props) if props else " corpo=" + json.dumps(rb)
        print(f"  {metodo.upper():6} {path}  params={params}{corpo}")
'
done
