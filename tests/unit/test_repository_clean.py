"""Nothing private reaches the repository: no model or map data, no folder of the machine that built it,
and no personal e-mail address in any commit."""
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = re.compile(r"\.(3dm|3dmbak|rhl|gpkg|shp|shx|dbf|cpg|geojson|tif|tiff|gdb|sqlite)$", re.I)
USER_FOLDER = re.compile(r"[A-Za-z]:[\/]+Users[\/]+[^\/\s\"']+", re.I)
TEXT = {".py", ".cs", ".md", ".txt", ".csproj", ".yml", ".json", ".toml", ".cfg", ".ini", ".manifest", ".config"}


def git(*arguments):
    done = subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return done.stdout if done.returncode == 0 else None


@unittest.skipIf(git("rev-parse", "--git-dir") is None, "not a git checkout")
class RepositoryClean(unittest.TestCase):
    def test_no_models_or_map_data_are_tracked(self):
        tracked = git("ls-files", "--cached", "--others", "--exclude-standard").splitlines()  # also what is about to be added
        self.assertEqual([f for f in tracked if DATA.search(f)], [])

    def test_no_model_or_map_data_was_ever_committed(self):
        names = git("log", "--all", "--name-only", "--pretty=format:").splitlines()
        self.assertEqual(sorted({f for f in names if DATA.search(f)}), [])

    def test_tracked_text_names_no_user_folder(self):
        found = []
        for name in git("ls-files", "--cached", "--others", "--exclude-standard").splitlines():
            path = ROOT / name
            if path.suffix.lower() in TEXT and path.is_file() and name != "tests/unit/test_repository_clean.py":
                for line in path.read_text("utf-8", "ignore").splitlines():
                    if USER_FOLDER.search(line) and not re.search(r"Users[\/]+(<|%|\{|Public|name|you|me)", line, re.I):
                        found.append(f"{name}: {line.strip()[:100]}")
        self.assertEqual(found, [])

    def test_commits_carry_no_private_address(self):
        people = set(git("log", "--all", "--format=%ae%n%ce").split())
        self.assertTrue(all(p.endswith("noreply.github.com") or p == "noreply@github.com" for p in people), people)


if __name__ == "__main__":
    unittest.main()
