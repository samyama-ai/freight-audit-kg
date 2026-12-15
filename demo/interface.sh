#!/usr/bin/env bash
# Stand up the freight audit graph in Samyama Graph Enterprise and open the
# built-in query console, for a walkthrough driven from the interface rather
# than a terminal transcript.
#
#   demo/interface.sh up       # start the engine, load the graph, print the URL
#   demo/interface.sh hosted   # same, but on https, for https://graph.samyama.cloud
#   demo/interface.sh down     # remove the container (the data directory stays)
#   demo/interface.sh reset    # stop and wipe the data directory
#   demo/interface.sh status   # what is running and what the graph holds
#
# The graph is the one in snapshots/freight-audit.sgsnap: generated carriers,
# shippers, contracts and invoices over real US Census and EIA indexes, with the
# ten audit rules already run. No client data of any kind.
set -euo pipefail

IMAGE="${IMAGE:-samyama:1.16.1-main-fefd822b-licensed}"
NAME="${NAME:-sgfreight}"
PORT="${PORT:-18161}"
GRAPH="${GRAPH:-freight-audit}"
DATA="${DATA:-$HOME/samyama-graph/run/1.16.1-freight/data}"
HOSTED="${HOSTED:-0}"          # 1 = serve https and allow the hosted console
CONSOLE_ORIGIN="${CONSOLE_ORIGIN:-https://graph.samyama.cloud}"
TLS="${TLS:-$HOME/samyama-graph/run/1.16.1-freight/tls}"
SCHEME=http; [ "$HOSTED" = 1 ] && SCHEME=https
URL="${SCHEME}://127.0.0.1:${PORT}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# A self-signed cert fails verification unless the client is told to trust it.
# CN=localhost with 127.0.0.1 in the SAN, so pointing SSL_CERT_FILE at the cert
# lets urllib verify properly rather than switching verification off.
[ "$HOSTED" = 1 ] && export SSL_CERT_FILE="$TLS/server.crt"
CURL=(curl -fsS); [ "$HOSTED" = 1 ] && CURL=(curl -fsS --cacert "$TLS/server.crt")

die() { printf '\n  %s\n\n' "$*" >&2; exit 1; }
say() { printf '  %s\n' "$*"; }

# Node count of $GRAPH, or 0 when the tenant or engine is not there yet.
graph_nodes() {
  "${CURL[@]}" --max-time 10 -X POST "$URL/api/query" -H 'Content-Type: application/json' \
    -d "{\"query\":\"MATCH (n) RETURN count(n)\",\"graph\":\"$GRAPH\"}" 2>/dev/null \
    | python -c 'import json,sys
try: print(json.load(sys.stdin)["records"][0][0])
except Exception: print(0)' 2>/dev/null || echo 0
}

# 1.16.1, not something newer, for two reasons that both bite this demo:
#   - every image BEFORE 1.16.1 has a stored XSS in the built-in console (#763),
#     and this walkthrough views imported data in that console;
#   - 1.17.0 carries an NLQ regression that refuses every claudecode answer
#     (schema-constrained JSON the provider cannot carry; fix d204a9e4 lands in
#     the v1.19.0 port), so NLQ would be dead on the newer image.
# Override IMAGE only if you have checked both.

# A cert the engine can serve. The SAN is what matters: a name the browser uses
# and the cert does not carry fails TLS however well the cert is trusted.
make_cert() {
  [ -s "$TLS/server.crt" ] && [ -s "$TLS/server.key" ] && return 0
  command -v openssl >/dev/null || die "openssl is needed to make the demo certificate."
  mkdir -p "$TLS" && chmod 700 "$TLS"
  cat > "$TLS/san.cnf" <<'CNF'
[req]
distinguished_name = dn
x509_extensions = v3
prompt = no
[dn]
CN = localhost
[v3]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = @san
[san]
DNS.1 = localhost
IP.1  = 127.0.0.1
IP.2  = ::1
CNF
  openssl req -x509 -newkey rsa:2048 -sha256 -days 825 -nodes \
    -keyout "$TLS/server.key" -out "$TLS/server.crt" -config "$TLS/san.cnf" 2>/dev/null \
    || die "openssl could not write the certificate into $TLS"
  chmod 600 "$TLS/server.key"
  say "made a self-signed certificate in $TLS"
}

cmd_up() {
  command -v docker >/dev/null || die "docker is not on PATH."
  docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || die "image $IMAGE is not present. docker images | grep samyama"
  [ -f "$ROOT/snapshots/freight-audit.sgsnap" ] \
    || die "no snapshot at snapshots/freight-audit.sgsnap -- build it with:
    python -m etl.download_data && python -m etl.loader --url $URL --graph $GRAPH
    python -m audit.runner --url $URL --graph $GRAPH
    python -m etl.snapshot export --url $URL --graph $GRAPH"

  # SAMYAMA_CORS_ORIGINS='*' panics tower-http at startup (a wildcard is refused
  # when credentials are allowed) and the port then resets every connection. The
  # built-in console is same-origin, so it needs no CORS header at all.
  [ "${SAMYAMA_CORS_ORIGINS:-}" = "*" ] \
    && die "SAMYAMA_CORS_ORIGINS='*' makes the engine panic on boot. Leave it unset."

  local nlq=() claude_bin=""
  claude_bin="$(readlink -f "$(command -v claude 2>/dev/null)" 2>/dev/null || true)"
  if [ -n "$claude_bin" ] && [ -x "$claude_bin" ]; then
    # The claude CLI is a static binary, so the container needs it and the
    # signed-in config -- no node runtime. NLQ then costs nothing and sends
    # nothing to a third-party key.
    nlq=(-v "$claude_bin:/usr/local/bin/claude:ro"
         -v "$HOME/.claude:/root/.claude"
         -e HOME=/root
         -e NLQ_ENABLED=true -e NLQ_PROVIDER=claudecode)
    [ -f "$HOME/.claude.json" ] && nlq+=(-v "$HOME/.claude.json:/root/.claude.json")
    say "NLQ: on (claudecode, using the signed-in CLI on this machine)"
  else
    say "NLQ: off -- no claude CLI on PATH. Cypher still works; /api/nlq answers 503."
  fi

  local tls=()
  if [ "$HOSTED" = 1 ]; then
    make_cert
    # Cert and key must BOTH be set: one without the other is fatal at startup,
    # by design, so an engine never looks encrypted while serving plaintext.
    # CORS_ORIGINS is also the only list the engine echoes Chrome's
    # Private-Network-Access opt-in to, so a public https page reaching this
    # loopback engine needs the origin named here even with TLS on both ends.
    tls=(-v "$TLS/server.crt:/run/tls/server.crt:ro"
         -v "$TLS/server.key:/run/tls/server.key:ro"
         -e SAMYAMA_TLS_CERT=/run/tls/server.crt
         -e SAMYAMA_TLS_KEY=/run/tls/server.key
         -e "SAMYAMA_CORS_ORIGINS=$CONSOLE_ORIGIN")
  fi

  mkdir -p "$DATA"
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  docker run -d --name "$NAME" \
    -p "127.0.0.1:${PORT}:8080" \
    -v "$DATA:/data" \
    -e SAMYAMA_INSECURE_TENANT_ADMIN=1 \
    "${tls[@]+"${tls[@]}"}" \
    "${nlq[@]+"${nlq[@]}"}" \
    "$IMAGE" samyama --host 0.0.0.0 --data-path /data >/dev/null

  printf '  waiting for the engine'
  local i
  for i in $(seq 1 40); do
    "${CURL[@]}" --max-time 2 "$URL/api/status" >/dev/null 2>&1 && break
    [ "$i" = 40 ] && { printf '\n'; docker logs "$NAME" 2>&1 | tail -20; die "engine did not answer on $URL"; }
    printf '.'; sleep 1
  done
  printf '\n'

  local lic
  lic="$(docker logs "$NAME" 2>&1 | grep -m1 -i "^License:" || true)"
  if [ -n "$lic" ]; then say "$lic"
  else say "License: (not printed -- check: docker logs $NAME | grep -i licen)"; fi

  # Create the tenant only if it is not already there; the API wants id, not name.
  if ! "${CURL[@]}" "$URL/api/tenants" | grep -q "\"id\":\"$GRAPH\""; then
    "${CURL[@]}" -X POST "$URL/api/tenants" -H 'Content-Type: application/json' \
      -d "{\"id\":\"$GRAPH\",\"name\":\"Freight Audit\"}" >/dev/null
    say "created tenant '$GRAPH'"
  fi

  # Import REFUSES a non-empty graph, because it appends rather than replaces and
  # would silently double every node. So re-running `up` must not import again.
  local have want
  have="$(graph_nodes)"
  want="$(python -c 'import json,sys;print(json.load(open(sys.argv[1]))["nodes"])' \
          "$ROOT/snapshots/manifest.json")"
  if [ "$have" = "$want" ]; then
    say "graph '$GRAPH' already holds $have nodes, matching the manifest -- not importing again"
  elif [ "${have:-0}" -gt 0 ] 2>/dev/null; then
    die "graph '$GRAPH' holds $have nodes but the manifest says $want.
    Import would append and duplicate. Start clean:  demo/interface.sh reset"
  else
    # The import verifies the file against snapshots/manifest.json and re-counts by
    # query afterwards. That matters: a degraded .sgsnap loads without an error and
    # leaves a near-empty graph, which only a count catches.
    ( cd "$ROOT" && python -m etl.snapshot import --url "$URL" --graph "$GRAPH" ) \
      || die "snapshot import failed. Is ~/projects/venv active?"
  fi

  if [ "$HOSTED" = 1 ]; then
    cat <<EOF

  FIRST, once per machine: open ${URL}/health in the browser and accept the
  certificate warning. The cert is self-signed, and until that exception exists
  the hosted console's request fails silently from inside the page -- the engine
  logs nothing and looks dead.

  Then open   ${CONSOLE_ORIGIN}
  and point it at   ${URL}

  Engine's own console (no exception beyond the cert warning, and the quickest
  way to tell an engine problem from a browser problem):
              ${URL}/

  API       ${URL}/api/query   {"query": "...", "graph": "${GRAPH}"}
  NLQ       ${URL}/api/nlq     {"question": "...", "graph": "${GRAPH}"}

  Walkthrough and talk track: demo/INTERFACE_DEMO.md
  Stop with: demo/interface.sh down

EOF
  else
    cat <<EOF

  Console   ${URL}/   (pick graph '${GRAPH}' in the tenant selector)
  API       ${URL}/api/query       {"query": "...", "graph": "${GRAPH}"}
  NLQ       ${URL}/api/nlq         {"question": "...", "graph": "${GRAPH}"}

  The hosted console at ${CONSOLE_ORIGIN} CANNOT reach this engine: an https
  page may not call an http endpoint. For that, run: demo/interface.sh hosted

  Walkthrough and talk track: demo/INTERFACE_DEMO.md
  Stop with: demo/interface.sh down

EOF
  fi
}

cmd_down() {
  docker rm -f "$NAME" >/dev/null 2>&1 && say "removed container $NAME" || say "no container $NAME"
  say "data directory kept at $DATA"
}

cmd_status() {
  docker ps --filter "name=^${NAME}$" --format '  {{.Names}}  {{.Image}}  {{.Status}}  {{.Ports}}' | grep . \
    || { say "not running"; return 0; }
  "${CURL[@]}" --max-time 3 "$URL/api/status" | sed 's/^/  /' || say "engine not answering"
  ( cd "$ROOT" && python - "$URL" "$GRAPH" <<'PY' 2>/dev/null || true
import json, sys, urllib.request
url, graph = sys.argv[1], sys.argv[2]
def q(c):
    req = urllib.request.Request(f"{url}/api/query",
                                 json.dumps({"query": c, "graph": graph}).encode(),
                                 {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))["records"][0][0]
print(f"  graph '{graph}': {q('MATCH (n) RETURN count(n)'):,} nodes, "
      f"{q('MATCH ()-[r]->() RETURN count(r)'):,} edges, "
      f"{q('MATCH (f:AuditFinding) RETURN count(f)'):,} findings, "
      f"${q('MATCH (f:AuditFinding) RETURN sum(f.overcharge)'):,.2f} recoverable")
PY
  )
}

cmd_reset() {
  cmd_down
  # The engine writes as root, so the host user cannot delete the data directory.
  # Borrow root from a throwaway container rather than asking for sudo.
  if [ -d "$DATA" ]; then
    docker run --rm -v "$(dirname "$DATA"):/wipe" alpine:latest \
      sh -c "rm -rf /wipe/$(basename "$DATA")" >/dev/null 2>&1 \
      || die "could not remove $DATA -- remove it by hand and re-run"
    say "removed $DATA"
  fi
  say "next: demo/interface.sh up"
}

case "${1:-up}" in
  up) cmd_up ;;
  hosted) HOSTED=1; SCHEME=https; URL="https://127.0.0.1:${PORT}"
          export SSL_CERT_FILE="$TLS/server.crt"
          CURL=(curl -fsS --cacert "$TLS/server.crt")
          cmd_up ;;
  down) cmd_down ;;
  reset) cmd_reset ;;
  status) cmd_status ;;
  *) die "usage: demo/interface.sh [up|hosted|down|reset|status]" ;;
esac
