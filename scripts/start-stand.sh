#!/usr/bin/env bash
set -euo pipefail

revision=2069ba1c622c7327395d329eccdbe4e8ea90349f
export RBP_SOURCE="${RBP_SOURCE:-./artifacts/stand}"
if [[ ! -d "$RBP_SOURCE/.git" ]]; then
    git clone --no-checkout https://github.com/mwinteringham/restful-booker-platform.git "$RBP_SOURCE"
fi
git -C "$RBP_SOURCE" checkout --detach "$revision"
(
    cd "$RBP_SOURCE"
    mvn -B -q -pl auth,booking,room,report,branding,message -am package -DskipTests -Drevision=qa
)
docker compose -p rbp-qa -f stand.compose.yml up -d --build
origin="http://127.0.0.1:${RBP_PORT:-38083}"
for attempt in {1..45}; do
    if curl -fsS --max-time 4 "$origin/api/room" >/dev/null &&
       curl -fsS --max-time 4 "$origin/api/booking/v3/api-docs" >/dev/null &&
       curl -fsS --max-time 4 "$origin/api/message/v3/api-docs" >/dev/null; then
        exit 0
    fi
    sleep 2
done
docker compose -p rbp-qa -f stand.compose.yml ps
exit 1
