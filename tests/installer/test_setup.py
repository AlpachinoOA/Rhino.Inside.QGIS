"""Checks the setup .exe without touching the user's QGIS, Rhino, Start menu or Apps list.

    python tests/installer/test_setup.py <empty work folder>

Profiles, program folder and Start menu go into the work folder, registry writes go
below HKCU\\Software\\RhinoInsideQgisSetupTest (deleted afterwards), and Rhino's
package tool is replaced by a stand-in that records how it was called.
"""
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import winreg
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXE = ROOT / "dist" / "RhinoInsideQGIS-Setup-0.3.0.exe"
TEST_KEY = r"Software\RhinoInsideQgisSetupTest"
APPS = TEST_KEY + r"\Software\Microsoft\Windows\CurrentVersion\Uninstall\RhinoInsideQGIS"
OLD_PLUGIN = TEST_KEY + r"\Software\McNeel\Rhinoceros\8.0\Plug-Ins\d2c4b7a1-5e90-4c3e-8f21-9a6b1d7e40c8"
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"))
    if not ok:
        failures.append(name)


def key_values(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return {winreg.EnumValue(key, i)[0]: winreg.EnumValue(key, i)[1]
                    for i in range(winreg.QueryInfoKey(key)[1])}
    except FileNotFoundError:
        return None


def delete_tree(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            children = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except FileNotFoundError:
        return
    for child in children:
        delete_tree(path + "\\" + child)
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)


def hold_a_new_file(plugins, seconds, held):
    """Opens a file in the folder setup unpacks into. Python's open() does not share deleting,
    so Windows refuses to rename the folder around it."""
    end = time.time() + 60
    while time.time() < end:
        for path in plugins.glob(".rhino_inside_qgis-new-*/metadata.txt"):
            try:
                with open(path, "rb"):
                    held.append(path.name)
                    time.sleep(seconds)
                return
            except OSError:
                pass
        time.sleep(0.002)



def update_checks(work):
    """The setup program's own look for a newer release, against a local stand-in for GitHub."""
    import hashlib
    import http.server
    import json

    data = b"MZ" + b"a setup program" * 500
    good = hashlib.sha256(data).hexdigest()
    state = {"digest": good, "host": "PLACEHOLDER"}

    def release(first_without_digest=False):
        def asset(name, digest, url):
            item = {"url": "https://api.github.com/x", "id": 1, "name": name, "label": None,
                    "uploader": {"login": "someone", "id": 2, "site_admin": False}, "content_type": "application/octet-stream",
                    "state": "uploaded", "size": len(data)}
            if digest:
                item["digest"] = "sha256:" + digest
            item.update({"download_count": 0, "browser_download_url": url})
            return item

        base = f"http://127.0.0.1:{state['port']}/"
        assets = [asset("RhinoInsideQGIS-Setup-0.9.0.exe", None if first_without_digest else state["digest"],
                        state["host"] or base + "file.exe")]
        if first_without_digest:  # a later asset has a digest: it must never be joined to the first one's name
            assets.append(asset("notes.zip", good, base + "notes.zip"))
        return json.dumps({"tag_name": "v0.9.0", "draft": False, "prerelease": False, "assets": assets})

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = (release(state.get("incomplete", False)).encode() if self.path.startswith("/latest") else data)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    state["port"] = server.server_port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/latest"
    log, folder = work / "update.log", work / "fetched"

    def probe(*extra):
        log.unlink(missing_ok=True)
        shutil.rmtree(folder, ignore_errors=True)
        code = subprocess.run([str(EXE), f"/update-url={url}", f"/log={log}", *extra], timeout=60).returncode
        return code, log.read_text("utf-8-sig") if log.exists() else ""

    try:
        state["host"] = ""
        code, text = probe("/check-update", "/current-version=0.3.0")
        check("a newer release is found", code == 0 and "newer 0.9.0" in text, f"{code} {text}")
        code, text = probe("/check-update", "/current-version=0.9.0")
        check("the same version is not an update", code == 5, f"{code} {text}")
        code, text = probe("/check-update", "/current-version=0.10.0")
        check("an older release is not an update", code == 5, f"{code} {text}")
        code, text = probe(f"/fetch-update={folder}", "/current-version=0.3.0")
        saved = folder / "RhinoInsideQGIS-Setup-0.9.0.exe"
        check("the download is kept when its checksum matches", code == 0 and saved.read_bytes() == data, f"{code} {text}")
        check("nothing else is left in the folder", sorted(p.name for p in folder.iterdir()) == [saved.name])
        state["digest"] = "0" * 64
        code, text = probe(f"/fetch-update={folder}", "/current-version=0.3.0")
        check("a file that does not match is refused and removed", code == 6 and not any(folder.iterdir()) if folder.exists() else code == 6,
              f"{code} {text}")
        state["digest"] = good
        state["host"] = "https://evil.example.com/RhinoInsideQGIS-Setup-0.9.0.exe"
        code, text = probe("/check-update", "/current-version=0.3.0")
        check("a foreign download address is never offered", code == 5, f"{code} {text}")
        state["host"] = ""
        state["incomplete"] = True
        code, text = probe("/check-update", "/current-version=0.3.0")
        check("an asset without a checksum is not joined to another asset's", code == 5, f"{code} {text}")
        code = subprocess.run([str(EXE), "/update-url=http://127.0.0.1:9/none", f"/log={log}", "/check-update",
                               "/current-version=0.3.0"], timeout=60).returncode
        check("offline means no update, not an error", code == 5)
    finally:
        server.shutdown()


def main(work):
    work = pathlib.Path(work).resolve() / "setup-test"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    delete_tree(TEST_KEY)
    profiles, program, menu, log = work / "profiles", work / "Program", work / "StartMenu", work / "log.txt"
    calls, fail_flag = work / "yak-calls.txt", work / "yak-fails"
    yak = work / "yak.cmd"
    yak.write_text("@echo off\r\n"
                   f'echo %1 %~2>>"{calls}"\r\n'
                   'if /i "%1"=="install" if not exist "%~2" exit /b 3\r\n'
                   f'if /i "%1"=="install" copy /y "%~2" "{work / "installed.yak"}" >nul\r\n'
                   f'if /i "%1"=="install" if exist "{fail_flag}" (echo simulated failure& exit /b 1)\r\n'
                   "exit /b 0\r\n", encoding="mbcs")
    base = ["/silent", f"/profiles-root={profiles}", f"/install-dir={program}", f"/start-menu={menu}",
            f"/yak={yak}", f"/registry-root={TEST_KEY}", f"/log={log}",
            f"/packages-dir={work / 'packages'}", f"/gh-libraries={work / 'GhLibraries'}"]

    def run(*extra, ignore=True, exe=EXE):
        command = [str(exe), *base, *(["/ignore-running"] if ignore else []), *extra]
        return subprocess.run(command, timeout=240).returncode

    def plugin(profile):
        return profiles / profile / "python" / "plugins" / "rhino_inside_qgis"

    def ini(profile):
        return profiles / profile / "QGIS" / "QGIS3.ini"

    try:
        running = "qgis" in subprocess.run(["tasklist"], capture_output=True, text=True,
                                           errors="replace").stdout.lower()
        if running:
            check("refuses while QGIS is running", run(ignore=False) == 3 and not profiles.exists())
        check("an unknown switch is refused", run("/nonsense") == 4)
        check("a profile name that leaves the folder is refused", run("/profiles=..") == 1)

        # an existing profile with settings, a user file, another plugin, and an old registration
        ini("default").parent.mkdir(parents=True)
        original = "[General]\r\nkeep=1\r\n\r\n[PythonPlugins]\r\nother=true\r\nrhino_inside_qgis=false\r\n\r\n[UI]\r\nx=2\r\n"
        ini("default").write_bytes(original.encode("utf-8"))
        (profiles / "default" / "my-project.gpkg").write_text("mine")
        other = profiles / "default" / "python" / "plugins" / "other_plugin"
        other.mkdir(parents=True)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, OLD_PLUGIN + r"\PlugIn") as key:
            winreg.SetValueEx(key, "FileName", 0, winreg.REG_SZ, r"C:\somewhere\old.rhp")

        check("installs", run("/profiles=default,work") == 0, log.read_text("utf-8-sig") if log.exists() else "")
        with zipfile.ZipFile(ROOT / "dist" / "rhino_inside_qgis-0.3.0.zip") as archive:
            wanted = {n.split("/", 1)[1]: archive.read(n) for n in archive.namelist() if not n.endswith("/")}
        for profile in ("default", "work"):
            got = {f.relative_to(plugin(profile)).as_posix(): f.read_bytes()
                   for f in plugin(profile).rglob("*") if f.is_file()}
            check(f"QGIS plugin in '{profile}' is exactly the package ({len(got)} files)", got == wanted)
        text = ini("default").read_text("utf-8")
        check("plugin switched on, other settings kept",
              text.count("rhino_inside_qgis=") == 1 and "rhino_inside_qgis=true" in text
              and all(item in text for item in ("keep=1", "other=true", "x=2")), text)
        check("a new profile gets the setting too", "rhino_inside_qgis=true" in ini("work").read_text("utf-8"))
        recorded = calls.read_text().split("\n")
        check("Rhino's package tool: old copy removed, then the package installed",
              recorded[0].startswith("uninstall rhino-inside-qgis") and recorded[1].startswith("install ")
              and recorded[1].strip().endswith("rhino-inside-qgis-0.3.0-rh8_12-win.yak"), str(recorded))
        with zipfile.ZipFile(work / "installed.yak") as archive:
            names = set(archive.namelist())
            same = all(archive.read("net7.0/" + n) == (ROOT / "dotnet" / "bin" / n).read_bytes()
                       for n in ("RhinoQgis.Rhino.rhp", "RhinoQgis.GH.gha"))
        check("the Rhino package holds the .rhp and .gha that were built, and no Rhino files",
              same and {"manifest.yml", "net7.0/RhinoQgis.Rhino.rhp", "net7.0/RhinoQgis.GH.gha"} <= names
              and not {"RhinoQgis.Rhino.rhp", "RhinoQgis.GH.gha"} & names
              and not any("rhinocommon" in n.lower() or n.lower() == "grasshopper.dll" for n in names), str(names))
        check("an earlier registration of this plug-in was removed", key_values(OLD_PLUGIN) is None)
        check("program folder has notices, examples and uninstaller, and no user guide",
              not (program / "USER-GUIDE.md").exists() and all((program / n).exists() for n in ("THIRD_PARTY_NOTICES.md", "licenses",
                                                    "examples", "uninstall.exe", "installed.txt")))
        shortcuts = sorted(p.name for p in menu.glob("*.lnk"))
        check("Start menu shortcuts", shortcuts == ["Grasshopper examples.lnk", "Uninstall.lnk"],
              str(shortcuts))
        apps = key_values(APPS) or {}
        check("Settings, Apps entry", apps.get("DisplayName") == "Rhino.Inside.QGIS"
              and apps.get("DisplayVersion") == "0.3.0" and "/uninstall" in apps.get("UninstallString", "")
              and apps.get("EstimatedSize", 0) > 500, str(apps))

        (plugin("default") / "stale.txt").write_text("old")
        check("installing again upgrades in place", run("/profiles=default") == 0
              and not (plugin("default") / "stale.txt").exists())
        meta = plugin("work") / "metadata.txt"
        text = meta.read_text("utf-8")
        meta.write_text(text.replace("version=0.3.0", "version=9.0.0"), "utf-8")
        check("a downgrade is refused", run("/profiles=work") == 1 and "9.0.0" in meta.read_text("utf-8"))
        check("a downgrade works when asked for", run("/profiles=work", "/allow-downgrade") == 0)

        fail_flag.write_text("x")
        check("a failing package tool is reported", run("/profiles=default") == 1
              and "simulated failure" in log.read_text("utf-8-sig"))
        check("what was installed stays recorded for uninstalling",
              "qgis|" in (program / "installed.txt").read_text("utf-8-sig"))
        fail_flag.unlink()
        check("running setup again repairs it", run("/profiles=default") == 0)

        runtime = profiles / "default" / "rhino_inside_qgis" / "runtime"
        runtime.mkdir(parents=True)
        (runtime / "copy.dll").write_text("x")
        user_log = profiles / "default" / "rhino_inside_qgis" / "plugin.log"
        user_log.write_text("log")
        calls.unlink()
        # started from the program folder, as Settings, Apps does
        code = run("/uninstall", exe=program / "uninstall.exe")
        check("uninstalls", code == 0, log.read_text("utf-8-sig")[-1500:])
        check("Rhino package removed", calls.read_text().startswith("uninstall rhino-inside-qgis"))
        check("QGIS plugins and the plugin's binary copies removed",
              not plugin("default").exists() and not plugin("work").exists() and not runtime.exists())
        text = ini("default").read_text("utf-8")
        check("QGIS setting removed, other settings kept", "rhino_inside_qgis" not in text
              and all(item in text for item in ("keep=1", "other=true", "x=2")), text)
        check("user files, logs and other plugins kept",
              (profiles / "default" / "my-project.gpkg").read_text() == "mine" and other.is_dir()
              and user_log.exists())
        check("Start menu folder and Apps entry removed", not menu.exists() and key_values(APPS) is None)
        for _ in range(40):
            if not program.exists():
                break
            time.sleep(0.5)
        check("the uninstaller removes its own folder", not program.exists(),
              str(list(program.iterdir()) if program.exists() else ""))

        # components can be chosen
        calls.unlink(missing_ok=True)
        check("QGIS only", run("/profiles=solo", "/no-rhino", "/no-enable") == 0 and plugin("solo").exists()
              and not calls.exists() and not ini("solo").exists())
        run("/uninstall")
        check("Rhino only", run("/no-qgis", "/profiles=none") == 0 and not plugin("none").exists()
              and "install " in calls.read_text())
        (program / "my notes.txt").parent.mkdir(exist_ok=True)
        (program / "my notes.txt").write_text("mine")
        check("a file the user added keeps the program folder",
              run("/uninstall") == 0 and (program / "my notes.txt").exists()
              and not (program / "USER-GUIDE.md").exists())

        # "Remove old installations": copies made by setup, from the ZIP and by hand
        shutil.rmtree(program, ignore_errors=True)
        run("/profiles=default")
        zipped = plugin("handmade")
        zipped.mkdir(parents=True)
        (zipped / "metadata.txt").write_text("[general]\nname=Rhino.Inside QGIS\nversion=0.0.9\n")
        ini("handmade").parent.mkdir(parents=True)
        ini("handmade").write_text("[PythonPlugins]\nrhino_inside_qgis=true\nkeep=true\n")
        lookalike = plugin("someoneelse")
        lookalike.mkdir(parents=True)
        (lookalike / "metadata.txt").write_text("[general]\nname=Another Plugin\nversion=1.0\n")
        package = work / "packages" / "rhino-inside-qgis"
        (package / "0.0.9").mkdir(parents=True)
        (work / "packages" / "daykit").mkdir()
        libraries = work / "GhLibraries"
        (libraries / "mine").mkdir(parents=True)
        for folder in (libraries, libraries / "mine"):
            (folder / "RhinoQgis.GH.gha").write_text("x")
        (libraries / "Other.gha").write_text("x")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, OLD_PLUGIN + r"\PlugIn") as key:
            winreg.SetValueEx(key, "FileName", 0, winreg.REG_SZ, r"C:\dev\old.rhp")
        calls.unlink(missing_ok=True)
        check("removes old installations", run("/remove-old") == 0, log.read_text("utf-8-sig")[-1500:])
        check("the setup-made copy is gone",
              not plugin("default").exists() and not menu.exists() and key_values(APPS) is None
              and not (program / "installed.txt").exists())
        text = ini("handmade").read_text("utf-8")
        check("a copy installed from the ZIP is gone and switched off",
              not zipped.exists() and "rhino_inside_qgis" not in text and "keep=true" in text, text)
        check("the old Rhino package and registration are gone",
              not package.exists() and key_values(OLD_PLUGIN) is None
              and "uninstall rhino-inside-qgis" in calls.read_text())
        check("hand-copied Grasshopper files are gone",
              not (libraries / "RhinoQgis.GH.gha").exists() and not (libraries / "mine" / "RhinoQgis.GH.gha").exists())
        check("other products are left alone",
              lookalike.exists() and (work / "packages" / "daykit").exists() and (libraries / "Other.gha").exists()
              and (profiles / "default" / "my-project.gpkg").exists() and other.is_dir())
        check("running it again with nothing to remove is fine", run("/remove-old") == 0)
        (plugin("default")).mkdir(parents=True)
        (plugin("default") / "metadata.txt").write_text("[general]\nname=Rhino.Inside QGIS\nversion=9.9.9\n")
        check("a clean install replaces even a newer old copy", run("/clean", "/profiles=default") == 0
              and "version=0.3.0" in (plugin("default") / "metadata.txt").read_text("utf-8"))
        # a virus scanner reading a file just unpacked, for a moment and for longer than setup waits
        for seconds, label in ((2, "briefly"), (25, "for longer than setup waits")):
            held = []
            scanner = threading.Thread(target=hold_a_new_file, args=(plugin("default").parent, seconds, held))
            scanner.start()
            code = run("/profiles=default")
            scanner.join()
            text = log.read_text("utf-8-sig")
            check(f"installs while a new file is held {label}",
                  held and code == 0 and all((plugin("default") / n).read_bytes() == b for n, b in wanted.items()),
                  f"held={held} code={code} {text[-800:]}")
            check(f"the copy fallback is used only when needed ({label})",
                  ("copying its files instead" in text) == (seconds > 20), text[-800:])
        run("/profiles=default")
        check("the next run clears what was left behind",
              not [p for p in plugin("default").parent.iterdir() if p.name.startswith(".")])
        update_checks(work)
        run("/uninstall")
    finally:
        delete_tree(TEST_KEY)
    check("the test registry branch is gone", key_values(TEST_KEY) is None)
    print(f"{len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
