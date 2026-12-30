#!/bin/bash
# Builds the public Android app (repo apps/android) with the Android tools in ~/android-build and leaves it as
# cache/Assistant-3.0.0.apk for the ISO's download page. Signed with this build machine's debug key (same as 2.0.0).
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=${REPO:-$PWD/repo}
B=~/android-build; export JAVA_HOME=$(ls -d $B/jdk/usr/lib/jvm/java-17-openjdk-*); export ANDROID_HOME=$B/sdk; export PATH=$JAVA_HOME/bin:$PATH
export JAVA_TOOL_OPTIONS="-Djavax.net.ssl.trustStore=$JAVA_HOME/lib/security/cacerts -Djavax.net.ssl.trustStorePassword=changeit -Djavax.net.ssl.trustStoreType=pkcs12"
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
cp -a "$REPO/apps/android/." "$W/"; echo "sdk.dir=$ANDROID_HOME" > "$W/local.properties"
( cd "$W" && $B/gradle-8.11.1/bin/gradle --no-daemon -q assembleRelease )
mkdir -p cache; cp "$W/app/build/outputs/apk/release/app-release.apk" cache/Assistant-3.0.0.apk
echo "built cache/Assistant-3.0.0.apk"
