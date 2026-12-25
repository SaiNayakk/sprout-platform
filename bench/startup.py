"""Host start time, container start to 'host up', for three images of the same jars. Rounds are interleaved."""
import datetime, json, re, statistics, subprocess, sys, time
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 5
HOSTS = {"edge": "160m", "trading": "160m", "money": "160m", "street": "160m"}
C = ["docker", "compose", "-f", "preprod/docker-compose.yml"]
def sh(*a, check=True):
    r = subprocess.run(a, capture_output=True, text=True)
    if check and r.returncode: print(r.stdout[-3000:], r.stderr[-3000:]); raise SystemExit(f"failed: {a}")
    return r.stdout + r.stderr
def ts(s): return datetime.datetime.fromisoformat(re.sub(r"(\.\d{6})\d*Z", r"\1+00:00", s))
sh(*C, "up", "-d", "--build", "--wait")
xmx = {h: re.search(r"-Xmx(\w+)", sh("docker", "exec", f"sprout-preprod-{h}-1", "sh", "-c", "echo $JAVA_OPTS")).group(1) for h in HOSTS}
for h in HOSTS:
    sh("docker", "tag", f"sprout-preprod-{h}", f"bench-{h}:jar")
    for v in ("unpacked", "archived"):
        out = sh("docker", "build", "--progress=plain", "-f", "bench/Dockerfile.unpacked", "--target", v, "--build-arg", f"HOST={h}",
                 "--build-arg", f"XMX={xmx[h]}", "-t", f"bench-{h}:{v}", ".")
        if v == "archived": print(h, xmx[h], "\n".join(l[:300] for l in out.splitlines() if "host.jsa" in l or "Exception" in l)[-1500:], flush=True)
res = {}
for n in range(ROUNDS):
    for h in HOSTS:
        for v in ("jar", "unpacked", "archived"):
            sh("docker", "tag", f"bench-{h}:{v}", f"sprout-preprod-{h}")
            sh(*C, "up", "-d", "--no-deps", "--no-build", "--force-recreate", "--wait", h)
            c = f"sprout-preprod-{h}-1"
            start = ts(sh("docker", "inspect", "-f", "{{.State.StartedAt}}", c).strip())
            up = [l for l in sh("docker", "logs", "-t", c).splitlines() if "host up" in l]
            mem = sh("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", c).split("MiB")[0]
            res.setdefault((h, v), []).append(((ts(up[0].split()[0]) - start).total_seconds(), float(mem)))
            print(n, h, v, res[h, v][-1], flush=True)
print("\n| host | variant | start, median s | min-max | memory MiB |\n|---|---|---|---|---|")
for (h, v), r in res.items():
    t = [x[0] for x in r]; print(f"| {h} | {v} | {statistics.median(t):.1f} | {min(t):.1f}-{max(t):.1f} | {statistics.median(x[1] for x in r):.0f} |")
