#!/usr/bin/env bash
# Check an earth-agent model server from outside (ADR 0041):
#
#     MODEL_HOST=203-0-113-7.sslip.io MODEL_TOKEN=... bash check.sh
#
# Passes only if the server refuses requests without the token, refuses the
# endpoints the app never uses, and answers a real chat request with it.
set -uo pipefail

MODEL_HOST="${MODEL_HOST:?set MODEL_HOST}"
MODEL_TOKEN="${MODEL_TOKEN:?set MODEL_TOKEN}"
MODEL="${MODEL:-qwen3.5:2b-q4_K_M}"
BASE="https://$MODEL_HOST"
failed=0

expect() {
  local want="$1" got="$2" what="$3"
  if [[ "$got" == "$want" ]]; then
    printf '  ok    %s (HTTP %s)\n' "$what" "$got"
  else
    printf '  FAIL  %s: expected HTTP %s, got %s\n' "$what" "$want" "$got"
    failed=1
  fi
}

code() { curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$@"; }

echo "Checking $BASE"
expect 401 "$(code "$BASE/api/tags")" "no token is refused"
expect 401 "$(code -H 'Authorization: Bearer wrong' "$BASE/api/tags")" "a wrong token is refused"
expect 401 "$(code -X POST -H "Authorization: Bearer $MODEL_TOKEN" "$BASE/api/pull" -d '{}')" \
  "model management is not exposed, even with the token"
expect 200 "$(code -H "Authorization: Bearer $MODEL_TOKEN" "$BASE/api/tags")" "the token is accepted"

echo "  ..    asking the model one short question (can take a minute on 2 cores)"
start=$(date +%s)
reply=$(curl -s --max-time 180 -H "Authorization: Bearer $MODEL_TOKEN" "$BASE/api/chat" -d "{
  \"model\": \"$MODEL\", \"stream\": false, \"think\": false, \"keep_alive\": -1,
  \"format\": {\"type\": \"object\", \"properties\": {\"question\": {\"type\": \"string\"}}, \"required\": [\"question\"]},
  \"options\": {\"temperature\": 0, \"num_predict\": 60},
  \"messages\": [{\"role\": \"user\", \"content\": \"Reword as JSON {question}: railfall in pune 2023 monsoon\"}]
}")
elapsed=$(( $(date +%s) - start ))
if [[ "$reply" == *'"content"'* ]]; then
  printf '  ok    the model answered in %ss\n' "$elapsed"
else
  printf '  FAIL  no answer from the model after %ss: %s\n' "$elapsed" "${reply:0:200}"
  failed=1
fi

if [[ $failed -eq 0 ]]; then echo "All checks passed."; else echo "Some checks failed."; fi
exit $failed
