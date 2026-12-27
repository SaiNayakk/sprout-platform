"""install-services.sh with a cache, against a pretend GitHub and Maven: what's installed is always the tagged code."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).with_name("install-services.sh")

GIT = """#!/usr/bin/env bash
if [ "$1" = ls-remote ]; then [ -s "$HOME/tag" ] && printf '%s\\trefs/tags/v1.0.0\\n' "$(cat "$HOME/tag")"; exit 0; fi
if [ "$1" = -C ]; then cat "$HOME/tag"; exit 0; fi
for dir; do :; done   # clone: the last argument is the folder
mkdir -p "$dir" && printf '<version>parent</version>\\n<version>1.0.0</version>\\n' > "$dir/pom.xml"
"""
MVN = """#!/usr/bin/env bash
echo built >> "$HOME/builds"
to="$HOME/.m2/repository/com/github/SaiNayakk/sprout-demo/1.0.0"
mkdir -p "$to" && cp "$HOME/tag" "$to/sprout-demo-1.0.0.jar" && cp pom.xml "$to/sprout-demo-1.0.0.pom"
"""


class InstallServices(unittest.TestCase):
    def setUp(self):
        self.home = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        for name, text in (("git", GIT), ("mvn", MVN)):
            f = self.home / "bin" / name
            f.parent.mkdir(exist_ok=True)
            f.write_text(text, encoding="utf-8", newline="\n")
            f.chmod(0o755)
        for host in ("one", "two"):   # two hosts name the same release
            (self.home / "hosts" / host).mkdir(parents=True)
            (self.home / "hosts" / host / "pom.xml").write_text("<sprout-demo.version>1.0.0</sprout-demo.version>\n", newline="\n")
        shutil.copy(SCRIPT, self.home / "hosts")
        self.jar = self.home / ".m2/repository/com/github/SaiNayakk/sprout-demo/1.0.0/sprout-demo-1.0.0.jar"

    def install(self, tag, cache=True):
        (self.home / "tag").write_text(tag)
        env = {k: v for k, v in os.environ.items() if k != "SERVICE_CACHE"}
        env["HOME"] = self.home.as_posix()
        if cache:
            env["SERVICE_CACHE"] = (self.home / "cache").as_posix()
        return subprocess.run([shutil.which("bash"), "-c", 'PATH="$(cd "$HOME/bin" && pwd):$PATH" exec bash "$HOME/hosts/install-services.sh"'],
                              env=env, capture_output=True, text=True)

    def builds(self):
        f = self.home / "builds"
        return len(f.read_text().splitlines()) if f.exists() else 0

    def test_a_release_two_hosts_name_is_built_once(self):
        r = self.install("aaa", cache=False)
        self.assertEqual((r.returncode, self.builds()), (0, 1), r.stderr)

    def test_without_a_cache_it_always_rebuilds(self):
        self.install("aaa", cache=False)
        self.install("aaa", cache=False)
        self.assertEqual(self.builds(), 2)

    def test_an_unmoved_tag_is_reused_and_replaces_whatever_was_installed(self):
        self.install("aaa")
        self.jar.write_text("from a working tree")
        r = self.install("aaa")
        self.assertEqual((r.returncode, self.builds(), self.jar.read_text()), (0, 1, "aaa"), r.stderr)

    def test_a_moved_tag_is_built_again(self):
        self.install("aaa")
        r = self.install("bbb")
        self.assertEqual((r.returncode, self.builds(), self.jar.read_text()), (0, 2, "bbb"), r.stderr)

    def test_a_missing_tag_fails(self):
        self.assertNotEqual(self.install("").returncode, 0)


if __name__ == "__main__":
    unittest.main()
