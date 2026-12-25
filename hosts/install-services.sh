#!/usr/bin/env bash
# Builds every service a host's release manifest names, from source, at exactly the tagged release,
# and installs it into the local Maven repository. The hosts then build from those.
#
#   hosts/install-services.sh            all hosts
#   hosts/install-services.sh edge       one host
#
# A manifest pins <sprout-NAME.version>X.Y.Z</sprout-NAME.version>; this builds tag vX.Y.Z of
# github.com/SaiNayakk/sprout-NAME. It always rebuilds, even if that version is already installed:
# a copy installed from a working tree could differ from the tag, and the gate must test the tag.
# (Why not a package host: see docs, Decisions, ADR-011.)
#
# With SERVICE_CACHE=<folder> (CI sets it), what a tag built is kept there under the commit the tag points
# to, and installed from there next time. The tag is looked up on GitHub every run, so a tag that moved
# is built again: what gets installed is still always the tagged code.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

hosts=("$@")
# every folder with a pom.xml is a host (common/ holds shared code, not a manifest)
[ ${#hosts[@]} -eq 0 ] && hosts=($(cd "$ROOT" && for d in */; do [ -f "$d/pom.xml" ] && echo "${d%/}"; done))

# every release the manifests name, once: the cell host names all of the other hosts' services again
releases="$(for host in "${hosts[@]}"; do
  grep -o '<sprout-[a-z-]*\.version>[^<]*<' "$ROOT/$host/pom.xml" | sed 's/<\(sprout-[a-z-]*\)\.version>\(.*\)</\1 \2/'
done | sort -u)"

CACHE="${SERVICE_CACHE:-}"
GROUP="$HOME/.m2/repository/com/github/SaiNayakk"

# the commit a release tag points to now (the last line is the commit itself when the tag is annotated)
tag_commit() {
  git ls-remote "https://github.com/SaiNayakk/$1.git" "refs/tags/v$2" "refs/tags/v$2^{}" | tail -1 | cut -f1
}

while read -r service version; do
  kept=""
  if [ -n "$CACHE" ]; then
    commit="$(tag_commit "$service" "$version")"
    [ -n "$commit" ] || { echo "$service has no tag v$version" >&2; exit 1; }
    kept="$CACHE/$service-$version-$commit"
    if [ -f "$kept/$service-$version.jar" ] && [ -f "$kept/$service-$version.pom" ]; then
      echo "$service $version: already built from $commit"
      rm -rf "$GROUP/$service/$version" && mkdir -p "$GROUP/$service/$version"
      cp "$kept"/* "$GROUP/$service/$version/"
      continue
    fi
  fi
  echo "$service $version: building tag v$version"
  git -c advice.detachedHead=false clone -q --depth 1 --branch "v$version" "https://github.com/SaiNayakk/$service.git" "$WORK/$service-$version"
  built=$(cd "$WORK/$service-$version" && sed -n 's:.*<version>\([^<]*\)</version>.*:\1:p' pom.xml | sed -n 2p)
  if [ "$built" != "$version" ]; then
    echo "tag v$version of $service declares version $built; refusing to install it as $version" >&2
    exit 1
  fi
  # a host uses a service's plain jar, never its runnable one: not repackaging saves about 70 MB each
  (cd "$WORK/$service-$version" && mvn -q -B install -DskipTests -Dspring-boot.repackage.skip=true </dev/null)
  if [ -n "$kept" ]; then
    # keep it only if the tag still points at what was just built
    [ "$(git -C "$WORK/$service-$version" rev-parse HEAD)" = "$commit" ] || { echo "tag v$version of $service moved during the build" >&2; exit 1; }
    rm -rf "$CACHE/$service-"[0-9]* && mkdir -p "$kept.part"
    cp "$GROUP/$service/$version/$service-$version".{jar,pom} "$kept.part/" && mv "$kept.part" "$kept"
  fi
  rm -rf "$WORK/$service-$version"   # one at a time, so the disk never holds all of them
done <<< "$releases"
