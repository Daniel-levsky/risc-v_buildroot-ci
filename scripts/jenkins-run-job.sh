#!/bin/sh
# Trigger a Jenkins job over the REST API, wait for it and print its console log.
# Exit code: 0 if the build result is SUCCESS.
# Usage: scripts/jenkins-run-job.sh [JENKINS_URL] [JOB] [TIMEOUT_SEC]
set -eu
URL="${1:-http://localhost:8080}"
JOB="${2:-risc-v_buildroot-ci}"
TIMEOUT="${3:-7200}"
AUTH="admin:${JENKINS_ADMIN_PASSWORD:-admin}"
JAR="$(mktemp)"
trap 'rm -f "$JAR"' EXIT

api() { curl -fsS -u "$AUTH" -b "$JAR" -c "$JAR" "$@"; }

echo "Waiting for Jenkins at $URL ..."
i=0
until api -o /dev/null "$URL/job/$JOB/api/json" 2>/dev/null; do
    i=$((i + 5)); [ "$i" -lt 300 ] || { echo "Jenkins did not come up"; exit 1; }
    sleep 5
done

# CSRF protection: a crumb is bound to the session cookie stored in $JAR.
CRUMB="$(api "$URL/crumbIssuer/api/xml?xpath=concat(//crumbRequestField,%22:%22,//crumb)")"
NEXT="$(api "$URL/job/$JOB/api/json?tree=nextBuildNumber" | sed -E 's/.*"nextBuildNumber":([0-9]+).*/\1/')"
echo "Triggering $JOB #$NEXT"
api -X POST -H "$CRUMB" "$URL/job/$JOB/build" -o /dev/null

BUILD="$URL/job/$JOB/$NEXT"
start=$(date +%s)
until api -o /dev/null "$BUILD/api/json" 2>/dev/null; do sleep 5; done   # left the queue
while api "$BUILD/api/json?tree=building" | grep -q '"building":true'; do
    [ $(( $(date +%s) - start )) -lt "$TIMEOUT" ] || { echo "Timeout"; exit 1; }
    sleep 30
    echo "... still running ($(( ($(date +%s) - start) / 60 )) min)"
done

api "$BUILD/consoleText"
RESULT="$(api "$BUILD/api/json?tree=result" | sed -E 's/.*"result":"?([A-Z_]+|null)"?.*/\1/')"
echo "Result: $RESULT"
[ "$RESULT" = "SUCCESS" ]
