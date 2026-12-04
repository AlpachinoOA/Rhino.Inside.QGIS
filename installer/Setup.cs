// Rhino.Inside.QGIS setup (docs/10-INSTALLER.md). Per user, no administrator rights.
// Compiled with the .NET Framework compiler that is part of Windows (C# 5), so building
// it downloads nothing and running it needs nothing beyond Windows 10 or 11.
//
// Installs: the QGIS plugin into chosen QGIS profiles (and switches it on), the Rhino
// plug-in and Grasshopper components as one Rhino package (with Rhino's own Yak tool),
// a program folder with the examples and uninstaller, Start menu shortcuts and
// an entry in Settings, Apps. It never installs QGIS or Rhino, and uninstalling never
// touches GeoPackages, .3dm files or Grasshopper definitions of the user.
//
// Switches: /silent  /profiles=a,b  /uninstall  /allow-downgrade  /force (skip the version checks)
//   /no-qgis  /no-rhino  /no-enable
//   /remove-old (only remove every copy found, then leave)  /clean (remove them, then install)
// For testing without touching the real user folders and registry:
//   /profiles-root=DIR /install-dir=DIR /start-menu=DIR /yak=FILE /registry-root=KEY
//   /packages-dir=DIR /gh-libraries=DIR
//   /no-registry /ignore-running /log=FILE /screenshot=FILE (with /page=N)
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Win32;

namespace RhinoQgisSetup
{
    internal sealed class Options
    {
        public bool Silent, Uninstall, AllowDowngrade, Force, NoRegistry, IgnoreRunning, NoUpdateCheck, CheckUpdate;
        public string UpdateUrl = Updates.LatestRelease, FetchUpdate, CurrentVersion = Product.Version;
        public int WaitForPid;
        public bool InstallQgis = true, InstallRhino = true, Enable = true, RemoveOld, Clean;
        public string PackagesDir, GrasshopperLibraries;
        public string ProfilesRoot, InstallDir, StartMenu, Yak, RegistryRoot = "", Log, Screenshot;
        public int Page;
        public List<string> Profiles = new List<string>();

        public static Options Parse(string[] args)
        {
            var o = new Options();
            foreach (var arg in args)
            {
                var split = arg.IndexOf('=');
                var name = (split < 0 ? arg : arg.Substring(0, split)).ToLowerInvariant();
                var value = split < 0 ? "" : arg.Substring(split + 1).Trim('"');
                switch (name)
                {
                    case "/silent": o.Silent = true; break;
                    case "/no-update-check": o.NoUpdateCheck = true; break;
                    case "/check-update": o.CheckUpdate = true; break;  // tests: look, report, leave
                    case "/fetch-update": o.FetchUpdate = value; break;  // tests: look, download into this folder, report
                    case "/update-url": o.UpdateUrl = value; break;  // tests: a loopback address is allowed here only
                    case "/current-version": o.CurrentVersion = value; break;  // tests
                    case "/wait-for-pid": o.WaitForPid = int.Parse(value); break;  // the plugin's update: wait for QGIS to end
                    case "/uninstall": o.Uninstall = true; break;
                    case "/allow-downgrade": o.AllowDowngrade = true; break;
                    case "/force": o.Force = true; break;
                    case "/no-qgis": o.InstallQgis = false; break;
                    case "/no-rhino": o.InstallRhino = false; break;
                    case "/no-enable": o.Enable = false; break;
                    case "/remove-old": o.RemoveOld = true; break;
                    case "/clean": o.Clean = true; break;
                    case "/packages-dir": o.PackagesDir = value; break;
                    case "/gh-libraries": o.GrasshopperLibraries = value; break;
                    case "/no-registry": o.NoRegistry = true; break;
                    case "/ignore-running": o.IgnoreRunning = true; break;
                    case "/profiles-root": o.ProfilesRoot = value; break;
                    case "/install-dir": o.InstallDir = value; break;
                    case "/start-menu": o.StartMenu = value; break;
                    case "/yak": o.Yak = value; break;
                    case "/registry-root": o.RegistryRoot = value.Trim('\\') + "\\"; break;
                    case "/log": o.Log = value; break;
                    case "/screenshot": o.Screenshot = value; break;
                    case "/page": o.Page = int.Parse(value); break;
                    case "/profiles": o.Profiles = value.Split(',').Select(p => p.Trim()).Where(p => p.Length > 0).ToList(); break;
                    default: throw new ArgumentException("Unknown switch: " + arg);
                }
            }
            var appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
            if (o.PackagesDir == null) o.PackagesDir = Path.Combine(appData, @"McNeel\Rhinoceros\packages\8.0");
            if (o.GrasshopperLibraries == null) o.GrasshopperLibraries = Path.Combine(appData, @"Grasshopper\Libraries");
            if (o.ProfilesRoot == null) o.ProfilesRoot = Path.Combine(appData, @"QGIS\QGIS3\profiles");
            if (o.InstallDir == null)
                o.InstallDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    @"Programs\" + Product.Name);
            if (o.StartMenu == null)
                o.StartMenu = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), Product.Name);
            if (o.Yak == null) o.Yak = Path.Combine(Detection.RhinoSystem(), "Yak.exe");
            return o;
        }
    }

    internal sealed class Detection
    {
        public readonly List<string> Qgis = new List<string>();
        public string Rhino = "";
        public string QgisProblem = "", RhinoProblem = "";
        public readonly List<string> Warnings = new List<string>();

        public static string ProgramFiles()
        {
            return Environment.GetEnvironmentVariable("ProgramW6432")
                ?? Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        }

        /// <summary>The System folder of Rhino 8: where Rhino's own setup recorded it (it can be on another
        /// drive), else the usual place.</summary>
        public static string RhinoSystem()
        {
            foreach (var hive in new[] { RegistryHive.LocalMachine, RegistryHive.CurrentUser })
            {
                try
                {
                    using (var root = RegistryKey.OpenBaseKey(hive, RegistryView.Registry64))
                    using (var key = root.OpenSubKey(@"SOFTWARE\McNeel\Rhinoceros\8.0\Install"))
                    {
                        var path = key == null ? null : key.GetValue("Path") as string;
                        if (!string.IsNullOrEmpty(path) && File.Exists(Path.Combine(path, "Rhino.exe"))) return path;
                    }
                }
                catch (Exception) { }
            }
            return Path.Combine(ProgramFiles(), @"Rhino 8\System");
        }

        public static Detection Run()
        {
            var d = new Detection();
            try
            {
                foreach (var folder in Directory.GetDirectories(ProgramFiles(), "QGIS *"))
                {
                    var match = Regex.Match(Path.GetFileName(folder), @"QGIS (\d+\.\d+(\.\d+)?)");
                    if (match.Success) d.Qgis.Add(match.Groups[1].Value);
                }
            }
            catch (IOException) { }
            if (d.Qgis.Count == 0)
                d.QgisProblem = "QGIS was not found. Install QGIS " + Product.TestedQgis + " (LTR) first.";
            else if (!d.Qgis.Any(v => new Version(v) >= new Version(3, 40)))
                d.QgisProblem = "QGIS 3.40 or newer is needed; found " + string.Join(", ", d.Qgis.ToArray()) + ".";
            else if (!d.Qgis.Contains(Product.TestedQgis))
                d.Warnings.Add("Tested with QGIS " + Product.TestedQgis + "; found " + string.Join(", ", d.Qgis.ToArray()) + ".");

            var exe = Path.Combine(RhinoSystem(), "Rhino.exe");
            if (File.Exists(exe))
            {
                var info = FileVersionInfo.GetVersionInfo(exe);
                d.Rhino = info.FileMajorPart + "." + info.FileMinorPart;
                if (new Version(d.Rhino) < new Version(Product.MinimumRhino))
                    d.RhinoProblem = "Rhino " + Product.MinimumRhino + " or newer is needed; found " + d.Rhino + ". Update Rhino.";
                else if (d.Rhino != Product.TestedRhino)
                    d.Warnings.Add("Tested with Rhino " + Product.TestedRhino + "; found " + d.Rhino + ".");
            }
            else d.RhinoProblem = "Rhino 8 was not found. Install it, with your own license, first.";
            return d;
        }
    }

    /// <summary>What was installed, one "kind|value" per line, so that uninstall removes exactly that.</summary>
    internal sealed class Record
    {
        private readonly string _file;
        public readonly List<KeyValuePair<string, string>> Items = new List<KeyValuePair<string, string>>();

        public Record(string installDir)
        {
            _file = Path.Combine(installDir, "installed.txt");
            if (!File.Exists(_file)) return;
            foreach (var line in File.ReadAllLines(_file, Encoding.UTF8))
            {
                var split = line.IndexOf('|');
                if (split > 0) Items.Add(new KeyValuePair<string, string>(line.Substring(0, split), line.Substring(split + 1)));
            }
        }

        /// <summary>Saved at once: a setup that stops half way can still be uninstalled.</summary>
        public void Add(string kind, string value)
        {
            if (Items.Any(i => i.Key == kind && string.Equals(i.Value, value, StringComparison.OrdinalIgnoreCase))) return;
            Items.Add(new KeyValuePair<string, string>(kind, value));
            Directory.CreateDirectory(Path.GetDirectoryName(_file));
            File.WriteAllLines(_file, Items.Select(i => i.Key + "|" + i.Value).ToArray(), Encoding.UTF8);
        }

        public IEnumerable<string> Of(string kind) { return Items.Where(i => i.Key == kind).Select(i => i.Value).ToList(); }
    }

    internal static class Engine
    {
        public const string PluginName = "rhino_inside_qgis";
        public const string PackageName = "rhino-inside-qgis";
        private const string PluginGuid = "d2c4b7a1-5e90-4c3e-8f21-9a6b1d7e40c8";
        private const string AppsKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\RhinoInsideQGIS";
        private const string RhinoPluginKey = @"Software\McNeel\Rhinoceros\8.0\Plug-Ins\" + PluginGuid;

        public static List<string> Running()
        {
            var names = new[] { "qgis", "qgis-bin", "qgis-ltr-bin", "Rhino" };
            return names.Where(n => Process.GetProcessesByName(n).Length > 0).ToList();
        }

        public static List<string> ProfilesIn(string root)
        {
            var found = Directory.Exists(root)
                ? Directory.GetDirectories(root).Select(Path.GetFileName).ToList() : new List<string>();
            if (found.Count == 0) found.Add("default");
            return found;
        }

        private static string ProfileFolder(Options o, string profile)
        {
            if (profile.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 || profile == "." || profile == "..")
                throw new InvalidOperationException("'" + profile + "' is not a profile name.");
            return Path.Combine(o.ProfilesRoot, profile);
        }

        public static string InstalledVersion(string pluginFolder)
        {
            var file = Path.Combine(pluginFolder, "metadata.txt");
            if (!File.Exists(file)) return "";
            var match = Regex.Match(File.ReadAllText(file), @"(?m)^version\s*=\s*([0-9.]+)\s*$");
            return match.Success ? match.Groups[1].Value : "";
        }

        private static Stream Resource(string name) { return Assembly.GetExecutingAssembly().GetManifestResourceStream(name); }

        /// <summary>Unpacks entries of the plugin package below <paramref name="folder"/>. <paramref name="keep"/>
        /// maps a path inside the plugin to a path inside the folder, or null to leave it out.</summary>
        private static void Unpack(string folder, Func<string, string> keep)
        {
            using (var payload = Resource("payload.zip"))
            using (var archive = new ZipArchive(payload, ZipArchiveMode.Read))
            {
                var root = Path.GetFullPath(folder) + Path.DirectorySeparatorChar;
                foreach (var entry in archive.Entries)
                {
                    if (!entry.FullName.StartsWith(PluginName + "/", StringComparison.Ordinal) || entry.FullName.EndsWith("/")) continue;
                    var wanted = keep(entry.FullName.Substring(PluginName.Length + 1));
                    if (wanted == null) continue;
                    var path = Path.GetFullPath(Path.Combine(folder, wanted));
                    if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidOperationException("The package holds an unsafe path.");
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    entry.ExtractToFile(path, true);
                }
            }
        }

        private static bool IsBlocked(Exception error)
        {
            return error is IOException || error is UnauthorizedAccessException;
        }

        /// <summary>Renames a folder, waiting while another program (often a virus scanner reading
        /// the files just unpacked) still holds something inside it.</summary>
        private static void Move(string from, string to)
        {
            for (var attempt = 1; ; attempt++)
            {
                try { Directory.Move(from, to); return; }
                catch (Exception error)
                {
                    if (!IsBlocked(error) || attempt == 12) throw;
                    System.Threading.Thread.Sleep(150 * attempt);  // about 10 s in all
                }
            }
        }

        private static void Copy(string from, string to)
        {
            Directory.CreateDirectory(to);
            foreach (var file in Directory.GetFiles(from)) File.Copy(file, Path.Combine(to, Path.GetFileName(file)), true);
            foreach (var folder in Directory.GetDirectories(from)) Copy(folder, Path.Combine(to, Path.GetFileName(folder)));
        }

        private static void TryDelete(string folder, bool wanted = true)
        {
            try { if (wanted && Directory.Exists(folder)) Directory.Delete(folder, true); }
            catch (Exception error) { if (!IsBlocked(error)) throw; }
        }

        /// <summary>Unpacks the plugin beside its final place, then swaps. A failure keeps the old one.</summary>
        public static void InstallPlugin(Options o, Record record, string profile, Action<string> say)
        {
            var target = Path.Combine(ProfileFolder(o, profile), @"python\plugins", PluginName);
            var before = InstalledVersion(target);
            if (before.Length > 0 && new Version(before) > new Version(Product.Version) && !o.AllowDowngrade)
                throw new InvalidOperationException("Profile '" + profile + "' has the newer version " + before +
                    ". Its link files may not open with " + Product.Version + ".");
            var plugins = Path.GetDirectoryName(target);
            Directory.CreateDirectory(plugins);
            foreach (var kind in new[] { "-new-*", "-old-*" })  // left by an earlier run
                foreach (var stale in Directory.GetDirectories(plugins, "." + PluginName + kind)) TryDelete(stale);
            var staging = Path.Combine(plugins, "." + PluginName + "-new-" + Guid.NewGuid().ToString("N").Substring(0, 8));
            var previous = staging.Replace("-new-", "-old-");
            try
            {
                Unpack(staging, name => name);
                if (InstalledVersion(staging) != Product.Version)
                    throw new InvalidOperationException("The package does not hold version " + Product.Version + ".");
                if (Directory.Exists(target)) Move(target, previous);
                try
                {
                    try { Move(staging, target); }
                    catch (Exception error)
                    {
                        if (!IsBlocked(error)) throw;
                        // something still holds the new folder: its files can be read, so copy them
                        say("The unpacked folder could not be renamed; copying its files instead.");
                        Copy(staging, target);
                    }
                }
                catch
                {
                    TryDelete(target);
                    if (Directory.Exists(previous)) Move(previous, target);
                    throw;
                }
            }
            finally
            {
                // the plugin is in place or the old one is back: a leftover folder is not a failure
                TryDelete(staging);
                TryDelete(previous, Directory.Exists(target));
            }
            record.Add("qgis", target);
            say("QGIS plugin " + (before.Length > 0 ? "updated from " + before : "installed") + " (profile '" + profile + "').");
            if (o.Enable)
            {
                var ini = Path.Combine(ProfileFolder(o, profile), @"QGIS\QGIS3.ini");
                SetPluginEnabled(ini, true);
                record.Add("enabled", ini);
                say("QGIS plugin switched on (profile '" + profile + "').");
            }
        }

        /// <summary>Sets or removes one line in the [PythonPlugins] section of QGIS3.ini.
        /// Every other line stays as it is.</summary>
        public static void SetPluginEnabled(string ini, bool enabled)
        {
            if (!enabled && !File.Exists(ini)) return;
            var lines = File.Exists(ini) ? File.ReadAllLines(ini, Encoding.UTF8).ToList() : new List<string>();
            var section = lines.FindIndex(l => l.Trim() == "[PythonPlugins]");
            if (section < 0)
            {
                if (!enabled) return;
                if (lines.Count > 0 && lines[lines.Count - 1].Length > 0) lines.Add("");
                lines.Add("[PythonPlugins]");
                section = lines.Count - 1;
            }
            var end = lines.FindIndex(section + 1, l => l.StartsWith("["));
            if (end < 0) end = lines.Count;
            for (var i = end - 1; i > section; i--)
                if (lines[i].StartsWith(PluginName + "=", StringComparison.Ordinal)) lines.RemoveAt(i);
            if (enabled) lines.Insert(section + 1, PluginName + "=true");
            Directory.CreateDirectory(Path.GetDirectoryName(ini));
            File.WriteAllLines(ini, lines.ToArray(), new UTF8Encoding(false));
        }

        private static int Yak(Options o, string arguments, out string output)
        {
            var start = new ProcessStartInfo(o.Yak, arguments)
            {
                UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true,
            };
            if (o.Yak.EndsWith(".cmd", StringComparison.OrdinalIgnoreCase))  // a test stand-in
                start = new ProcessStartInfo("cmd.exe", "/c \"\"" + o.Yak + "\" " + arguments + "\"")
                {
                    UseShellExecute = false, CreateNoWindow = true,
                    RedirectStandardOutput = true, RedirectStandardError = true,
                };
            var text = new StringBuilder();
            using (var process = new Process { StartInfo = start })
            {
                process.OutputDataReceived += (s, e) => { if (e.Data != null) lock (text) text.AppendLine(e.Data); };
                process.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (text) text.AppendLine(e.Data); };
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                if (!process.WaitForExit(180000))
                {
                    process.Kill();
                    output = "Rhino's package tool did not finish in three minutes.";
                    return -1;
                }
                process.WaitForExit();
                output = text.ToString().Trim();
                return process.ExitCode;
            }
        }

        /// <summary>The Rhino plug-in and the Grasshopper components, as one Rhino package.</summary>
        public static void InstallRhinoPackage(Options o, Record record, Action<string> say)
        {
            if (!File.Exists(o.Yak)) throw new InvalidOperationException("Rhino's package tool was not found: " + o.Yak);
            RemoveOwnRegistration(o, say);
            var folder = Path.Combine(Path.GetTempPath(), "rq-setup-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(folder);
            try
            {
                var package = Path.Combine(folder, Product.PackageFile);
                using (var source = Resource("package.yak"))
                using (var target = File.Create(package)) source.CopyTo(target);
                string output;
                Yak(o, "uninstall " + PackageName, out output);  // an older copy; failing is fine
                var code = Yak(o, "install \"" + package + "\"", out output);
                if (output.Length > 0) say(output);
                if (code != 0) throw new InvalidOperationException("Rhino could not install the package: " + output);
            }
            finally
            {
                try { Directory.Delete(folder, true); }
                catch (IOException) { }
            }
            record.Add("rhino", PackageName);
            say("Rhino plug-in and Grasshopper components installed (Rhino package '" + PackageName + "').");
        }

        public static void RemoveRhinoPackage(Options o, string folder)
        {
            string output = "";
            if (File.Exists(o.Yak)) Yak(o, "uninstall " + PackageName, out output);
            // what Rhino's tool left behind, or everything when Rhino is gone
            if (Directory.Exists(folder) && string.Equals(System.IO.Path.GetFileName(folder), PackageName, StringComparison.OrdinalIgnoreCase))
                Directory.Delete(folder, true);
        }

        /// <summary>The file a registration of this plug-in points at ("" when unknown), or null.</summary>
        public static string RegisteredPlugin(Options o)
        {
            if (o.NoRegistry) return null;
            using (var key = Registry.CurrentUser.OpenSubKey(o.RegistryRoot + RhinoPluginKey))
            {
                if (key == null) return null;
                using (var plugin = key.OpenSubKey("PlugIn"))
                    return plugin == null ? "" : Convert.ToString(plugin.GetValue("FileName", ""));
            }
        }

        /// <summary>An earlier, separate registration of this same plug-in would compete with the
        /// package. Only this plug-in's own key is ever removed.</summary>
        public static void RemoveOwnRegistration(Options o, Action<string> say)
        {
            if (o.NoRegistry) return;
            var path = o.RegistryRoot + RhinoPluginKey;
            using (var key = Registry.CurrentUser.OpenSubKey(path))
                if (key == null) return;
            Registry.CurrentUser.DeleteSubKeyTree(path, false);
            say("Removed an earlier registration of the Rhino plug-in.");
        }

        private static void Shortcut(string path, string target, string arguments, string description)
        {
            var shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            var link = shell.GetType().InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { path });
            Action<string, object> set = (name, value) =>
                link.GetType().InvokeMember(name, BindingFlags.SetProperty, null, link, new[] { value });
            set("TargetPath", target);
            set("Arguments", arguments);
            set("Description", description);
            link.GetType().InvokeMember("Save", BindingFlags.InvokeMethod, null, link, null);
        }

        /// <summary>The program folder (examples, notices, uninstaller), Start menu and Apps entry.</summary>
        public static void InstallProgram(Options o, Record record, Action<string> say)
        {
            Directory.CreateDirectory(o.InstallDir);
            record.Add("program", o.InstallDir);
            Unpack(o.InstallDir, name =>
                name == "THIRD_PARTY_NOTICES.md" || name.StartsWith("licenses/")
                    || name.StartsWith("examples/") ? name : null);
            var uninstaller = Path.Combine(o.InstallDir, "uninstall.exe");
            var self = Assembly.GetExecutingAssembly().Location;
            if (!string.Equals(self, uninstaller, StringComparison.OrdinalIgnoreCase)) File.Copy(self, uninstaller, true);
            say("Examples and uninstaller copied to " + o.InstallDir + ".");

            Directory.CreateDirectory(o.StartMenu);
            record.Add("startmenu", o.StartMenu);
                // earlier versions installed a user guide: an upgrade takes it away
                foreach (var old in new[] { Path.Combine(o.StartMenu, "User guide.lnk"), Path.Combine(o.InstallDir, "USER-GUIDE.md") })
                    if (File.Exists(old)) File.Delete(old);
            Shortcut(Path.Combine(o.StartMenu, "Grasshopper examples.lnk"), Path.Combine(o.InstallDir, "examples"), "",
                "Example Grasshopper definitions");
            Shortcut(Path.Combine(o.StartMenu, "Uninstall.lnk"), uninstaller, "/uninstall", "Remove " + Product.Name);
            say("Start menu shortcuts created.");

            if (o.NoRegistry) return;
            var apps = o.RegistryRoot + AppsKey;
            using (var key = Registry.CurrentUser.CreateSubKey(apps))
            {
                key.SetValue("DisplayName", Product.Name);
                key.SetValue("DisplayVersion", Product.Version);
                key.SetValue("Publisher", "Rhino.Inside.QGIS developers");
                key.SetValue("InstallLocation", o.InstallDir);
                key.SetValue("DisplayIcon", uninstaller);
                key.SetValue("UninstallString", "\"" + uninstaller + "\" /uninstall");
                key.SetValue("QuietUninstallString", "\"" + uninstaller + "\" /uninstall /silent");
                var bytes = new DirectoryInfo(o.InstallDir).GetFiles("*", SearchOption.AllDirectories).Sum(f => f.Length)
                    + record.Of("qgis").Where(Directory.Exists)
                        .Sum(d => new DirectoryInfo(d).GetFiles("*", SearchOption.AllDirectories).Sum(f => f.Length));
                key.SetValue("EstimatedSize", (int)(bytes / 1024), RegistryValueKind.DWord);
                key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
            record.Add("apps", apps);
            say("Added to Settings, Apps.");
        }

        public static void Install(Options o, IList<string> profiles, Action<string> say)
        {
            var record = new Record(o.InstallDir);
            if (o.InstallQgis)
                foreach (var profile in profiles) InstallPlugin(o, record, profile, say);
            InstallProgram(o, record, say);  // before Rhino, so that a failure there can be uninstalled
            if (o.InstallRhino) InstallRhinoPackage(o, record, say);
        }

        /// <summary>Removes only what the record names, and checks that each thing is ours.
        /// Returns readable problems; the rest is still removed.</summary>
        public static List<string> Uninstall(Options o, Action<string> say)
        {
            var record = new Record(o.InstallDir);
            var problems = new List<string>();
            Action<string, Action> attempt = (what, work) =>
            {
                try { work(); }
                catch (Exception error) { problems.Add(what + ": " + error.Message); say(what + " failed: " + error.Message); }
            };
            foreach (var package in record.Of("rhino"))
                attempt("Rhino package", () =>
                {
                    if (package != PackageName) return;
                    if (!File.Exists(o.Yak)) { say("Rhino is no longer installed; its package folder was left."); return; }
                    string output;
                    if (Yak(o, "uninstall " + PackageName, out output) != 0) throw new InvalidOperationException(output);
                    say("Rhino plug-in and Grasshopper components removed.");
                    RemoveOwnRegistration(o, say);
                });
            foreach (var ini in record.Of("enabled"))
                attempt("QGIS setting", () => SetPluginEnabled(ini, false));
            foreach (var target in record.Of("qgis"))
                attempt("QGIS plugin", () =>
                {
                    // the record is a plain file: only ever delete a folder that is recognisably ours
                    if (!string.Equals(Path.GetFileName(target), PluginName, StringComparison.OrdinalIgnoreCase)) return;
                    if (Directory.Exists(target) && File.Exists(Path.Combine(target, "metadata.txt")))
                    {
                        Directory.Delete(target, true);
                        say("Removed " + target);
                    }
                    var plugins = Path.GetDirectoryName(target);
                    var profile = plugins == null ? null : Path.GetDirectoryName(Path.GetDirectoryName(plugins));
                    if (profile == null) return;
                    var runtime = Path.Combine(profile, PluginName, "runtime");  // binary copies the plugin made
                    if (Directory.Exists(runtime)) Directory.Delete(runtime, true);
                });
            foreach (var folder in record.Of("startmenu"))
                attempt("Start menu", () =>
                {
                    foreach (var name in new[] { "User guide.lnk", "Grasshopper examples.lnk", "Uninstall.lnk" })
                        File.Delete(Path.Combine(folder, name));
                    if (Directory.Exists(folder) && !Directory.EnumerateFileSystemEntries(folder).Any()) Directory.Delete(folder);
                });
            foreach (var key in record.Of("apps"))
                attempt("Apps entry", () =>
                {
                    if (key.EndsWith(AppsKey, StringComparison.Ordinal)) Registry.CurrentUser.DeleteSubKeyTree(key, false);
                });
            if (problems.Count == 0)
                attempt("Program folder", () => RemoveProgramFolder(o, say));
            say("Your link GeoPackages, Rhino files and Grasshopper definitions were not touched.");
            return problems;
        }

        private static void RemoveProgramFolder(Options o, Action<string> say)
        {
            var folder = o.InstallDir;
            if (!File.Exists(Path.Combine(folder, "installed.txt"))) return;
            var self = Assembly.GetExecutingAssembly().Location;
            var inside = self.StartsWith(Path.GetFullPath(folder) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
            // only the files setup puts there; anything the user added keeps the folder
            foreach (var name in new[] { "installed.txt", "USER-GUIDE.md", "THIRD_PARTY_NOTICES.md" })
                File.Delete(Path.Combine(folder, name));
            foreach (var name in new[] { "licenses", "examples" })
            {
                var sub = Path.Combine(folder, name);
                if (Directory.Exists(sub)) Directory.Delete(sub, true);
            }
            if (!inside)
            {
                File.Delete(Path.Combine(folder, "uninstall.exe"));
                if (!Directory.EnumerateFileSystemEntries(folder).Any()) Directory.Delete(folder);
            }
            else
            {
                // a running program cannot delete itself: a hidden command does it a moment later,
                // and removes the folder only if nothing else is left in it
                var command = "/c ping 127.0.0.1 -n 4 >nul & del /f /q \"" + self + "\" & rmdir \"" + folder + "\"";
                Process.Start(new ProcessStartInfo("cmd.exe", command)
                {
                    CreateNoWindow = true, UseShellExecute = false, WorkingDirectory = Path.GetTempPath(),
                });
            }
            say("Program folder removed.");
        }
    }

    /// <summary>One earlier copy, or part of one, found on this computer.</summary>
    internal sealed class OldItem
    {
        public string Kind, Path, Text;

        public OldItem(string kind, string path, string text) { Kind = kind; Path = path; Text = text; }
    }

    /// <summary>Earlier installations, however they were made: by this setup, from the plugin ZIP,
    /// or by hand. Only things recognisably belonging to this product are ever listed.</summary>
    internal static class OldCopies
    {
        private const string GrasshopperFile = "RhinoQgis.GH.gha";

        private static bool IsOurPlugin(string folder)
        {
            var file = System.IO.Path.Combine(folder, "metadata.txt");
            return File.Exists(file) && Regex.IsMatch(File.ReadAllText(file), @"(?m)^name\s*=\s*Rhino\.Inside QGIS\s*$");
        }

        public static List<OldItem> Find(Options o)
        {
            var found = new List<OldItem>();
            if (new Record(o.InstallDir).Items.Count > 0)
                found.Add(new OldItem("setup", o.InstallDir, "An installation made by setup: " + o.InstallDir));
            if (Directory.Exists(o.ProfilesRoot))
                foreach (var profile in Directory.GetDirectories(o.ProfilesRoot))
                {
                    var name = System.IO.Path.GetFileName(profile);
                    var plugin = System.IO.Path.Combine(profile, @"python\plugins", Engine.PluginName);
                    if (IsOurPlugin(plugin))
                        found.Add(new OldItem("qgis", plugin, "QGIS plugin " + Engine.InstalledVersion(plugin) + " in profile '" + name + "'"));
                    var runtime = System.IO.Path.Combine(profile, Engine.PluginName, "runtime");
                    if (Directory.Exists(runtime))
                        found.Add(new OldItem("runtime", runtime, "Program copies the plugin made in profile '" + name + "'"));
                }
            var package = System.IO.Path.Combine(o.PackagesDir, Engine.PackageName);
            if (Directory.Exists(package))
                found.Add(new OldItem("rhino", package, "Rhino package '" + Engine.PackageName + "' (plug-in and Grasshopper components)"));
            var registered = Engine.RegisteredPlugin(o);
            if (registered != null)
                found.Add(new OldItem("registration", registered, "Rhino plug-in registration" + (registered.Length > 0 ? ": " + registered : "")));
            if (Directory.Exists(o.GrasshopperLibraries))
            {
                var places = new[] { o.GrasshopperLibraries }.Concat(Directory.GetDirectories(o.GrasshopperLibraries));
                foreach (var folder in places)
                {
                    var file = System.IO.Path.Combine(folder, GrasshopperFile);
                    if (File.Exists(file)) found.Add(new OldItem("gha", file, "Grasshopper components copied by hand: " + file));
                }
            }
            return found;
        }

        /// <summary>Removes what Find lists. Returns readable problems.</summary>
        public static List<string> Remove(Options o, Action<string> say)
        {
            var problems = new List<string>();
            Action<string, Action> attempt = (what, work) =>
            {
                try { work(); say("Removed: " + what); }
                catch (Exception error) { problems.Add(what + ": " + error.Message); say("Could not remove " + what + ": " + error.Message); }
            };
            // an installation of setup's own first: it knows its shortcuts and Apps entry
            if (Find(o).Any(i => i.Kind == "setup")) problems.AddRange(Engine.Uninstall(o, say));
            foreach (var item in Find(o))
            {
                var current = item;
                if (current.Kind == "qgis")
                    attempt(current.Text, () =>
                    {
                        var profile = System.IO.Path.GetDirectoryName(System.IO.Path.GetDirectoryName(System.IO.Path.GetDirectoryName(current.Path)));
                        Directory.Delete(current.Path, true);
                        Engine.SetPluginEnabled(System.IO.Path.Combine(profile, @"QGIS\QGIS3.ini"), false);
                    });
                else if (current.Kind == "runtime")
                    attempt(current.Text, () => Directory.Delete(current.Path, true));
                else if (current.Kind == "rhino")
                    attempt(current.Text, () => Engine.RemoveRhinoPackage(o, current.Path));
                else if (current.Kind == "registration")
                    attempt(current.Text, () => Engine.RemoveOwnRegistration(o, line => { }));
                else if (current.Kind == "gha")
                    attempt(current.Text, () => File.Delete(current.Path));
            }
            return problems;
        }
    }

    /// <summary>A step-by-step wizard for installing, and a short one for uninstalling.</summary>
    internal sealed class Wizard : Form
    {
        private readonly Options _options;
        private readonly Detection _found;
        private readonly Label _title = new Label { AutoSize = false, Left = SideWidth + 28, Top = 20, Width = 500, Height = 34, UseMnemonic = false };
        private readonly Label _subtitle = new Label { AutoSize = false, Left = SideWidth + 30, Top = 56, Width = 500, Height = 20, ForeColor = Theme.Muted };
        private readonly Panel _body = new Panel { Left = SideWidth, Top = 86, Width = PageWidth, Height = 346 };
        private readonly Button _back = Theme.Button("Back", false, SideWidth + 224);
        private readonly Button _next = Theme.Button("Next", true, SideWidth + 428);
        private readonly Button _cancel = Theme.Button("Cancel", false, SideWidth + 326);

        private readonly SideBar _side = new SideBar { Left = 0, Top = 0, Width = SideWidth, Height = 500 };
        private const int SideWidth = 210, PageWidth = 550;
        private CheckBox _wantQgis, _wantRhino, _wantEnable;
        private CheckedListBox _profiles;
        private TextBox _log;
        private ProgressBar _progress;
        private int _page;
        private bool _busy;
        private string _failure = "";
        private NewerRelease _update;
        private bool _downloading;
        private System.Windows.Forms.Timer _waiter;

        // pages: install 0 welcome, 1 components, 2 ready, 3 working, 4 finished
        public Wizard(Options options)
        {
            _options = options;
            _found = Detection.Run();
            Text = Product.Name + " " + Product.Version + (options.Uninstall ? " Uninstall" : " Setup");
            ClientSize = new Size(SideWidth + PageWidth, 500);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            Font = new Font("Segoe UI", 9.25f);
            BackColor = Color.White;
            Icon = Theme.AppIcon();
            AutoScaleMode = AutoScaleMode.Font;
            _title.Font = new Font("Segoe UI Semibold", 17f);
            _side.Steps = options.Uninstall ? new[] { "Remove", "Removing", "Done" }
                : new[] { "Welcome", "Components", "Review", "Install", "Done" };
            _side.Version = Product.Version;
            foreach (var control in new Control[] { _side, _title, _subtitle, _body, _back, _next, _cancel })
                Controls.Add(control);
            Controls.Add(new Label { Left = SideWidth, Top = 440, Width = PageWidth, Height = 1, BackColor = Theme.Line });
            _back.Click += (s, e) => Show_(_page - 1);
            _next.Click += (s, e) => Forward();
            _cancel.Click += (s, e) => Close();
            AcceptButton = _next;
            CancelButton = _cancel;
            FormClosing += (s, e) => { if (_busy) e.Cancel = true; };  // never stop half way
            BuildChoices();
            Show_(options.Page);
            if (!options.Uninstall && !options.NoUpdateCheck) LookForUpdate();
            if (options.WaitForPid > 0) WaitForQgis();
        }

        /// <summary>Asks GitHub in the background; the Welcome page shows a banner when something newer is there.</summary>
        private void LookForUpdate()
        {
            var worker = new BackgroundWorker();
            worker.DoWork += (s, e) => e.Result = Updates.Check(_options.CurrentVersion, _options.UpdateUrl, IsTestAddress());
            worker.RunWorkerCompleted += (s, e) =>
            {
                if (e.Error != null || e.Cancelled) return;
                _update = e.Result as NewerRelease;
                if (_update != null && _page == 0 && !_busy) Show_(0);
            };
            worker.RunWorkerAsync();
        }

        private bool IsTestAddress()
        {
            return _options.UpdateUrl != Updates.LatestRelease;
        }

        /// <summary>Started by the plugin's update button: setup opens at once and goes on when QGIS has ended.</summary>
        private void WaitForQgis()
        {
            _waiter = new System.Windows.Forms.Timer { Interval = 700 };
            _waiter.Tick += (s, e) =>
            {
                var open = false;
                try { open = !Process.GetProcessById(_options.WaitForPid).HasExited; }
                catch (ArgumentException) { }
                if (open) return;
                _waiter.Stop();
                _options.WaitForPid = 0;
                if (_page == 0 && !_busy) Show_(0);
            };
            _waiter.Start();
        }

        private void DownloadUpdate()
        {
            if (_update == null || _downloading) return;
            _downloading = true;
            var release = _update;
            var folder = Path.Combine(Path.GetTempPath(), "rhino-inside-qgis-setup-" + Guid.NewGuid().ToString("N").Substring(0, 8));
            Heading("Downloading " + release.Version, "Checked against GitHub's checksum before it is used");
            _body.Controls.Clear();
            _back.Enabled = _next.Enabled = _cancel.Enabled = false;
            var status = Words("Downloading\u2026", 40, 30);
            _busy = true;
            var worker = new BackgroundWorker { WorkerReportsProgress = true };
            worker.DoWork += (s, e) => e.Result = Updates.Download(release, folder, IsTestAddress(), done => worker.ReportProgress((int)(done * 100 / release.Size)));
            worker.ProgressChanged += (s, e) => status.Text = "Downloading\u2026 " + e.ProgressPercentage + " %";
            worker.RunWorkerCompleted += (s, e) =>
            {
                _busy = false;
                _downloading = false;
                if (e.Error != null)
                {
                    _update = null;
                    Show_(0);
                    Ask("The newer version could not be used: " + e.Error.Message + "\r\nThis version is still available to install.");
                    return;
                }
                Process.Start(new ProcessStartInfo((string)e.Result, "/no-update-check") { UseShellExecute = true });
                Close();
            };
            worker.RunWorkerAsync();
        }

        private void BuildChoices()
        {
            _wantQgis = new CheckBox { Text = "QGIS plugin", AutoSize = true, Checked = _options.InstallQgis && _found.QgisProblem.Length == 0 };
            _wantRhino = new CheckBox { Text = "Rhino plug-in and Grasshopper components", AutoSize = true, Checked = _options.InstallRhino && _found.RhinoProblem.Length == 0 };
            _wantEnable = new CheckBox { Text = "Switch the plugin on in QGIS", AutoSize = true, Checked = _options.Enable };
            _profiles = new CheckedListBox { CheckOnClick = true, IntegralHeight = false };
            foreach (var profile in Engine.ProfilesIn(_options.ProfilesRoot))
                _profiles.Items.Add(profile, _options.Profiles.Count > 0 ? _options.Profiles.Contains(profile) : profile == "default");
            if (_found.QgisProblem.Length > 0 && !_options.Force) _wantQgis.Enabled = false;
            if (_found.RhinoProblem.Length > 0 && !_options.Force) _wantRhino.Enabled = false;
            _wantQgis.CheckedChanged += (s, e) => _profiles.Enabled = _wantEnable.Enabled = _wantQgis.Checked;
        }

        private Label Words(string text, int top, int height, bool muted = false, int left = 30)
        {
            var label = new Label { Text = text, Left = left, Top = top, Width = PageWidth - 30 - left, Height = height, ForeColor = muted ? Theme.Muted : Theme.Ink, UseMnemonic = false };
            _body.Controls.Add(label);
            return label;
        }

        private void Place(Control control, int left, int top)
        {
            control.Left = left;
            control.Top = top;
            _body.Controls.Add(control);
        }

        private List<string> Chosen() { return _profiles.CheckedItems.Cast<string>().ToList(); }

        private void Heading(string title, string subtitle) { _title.Text = title; _subtitle.Text = subtitle; }

        private Panel Card(int top, int height)
        {
            var card = new Panel { Left = 30, Top = top, Width = PageWidth - 60, Height = height, BackColor = Theme.Card };
            card.Paint += (s, e) => ControlPaint.DrawBorder(e.Graphics, card.ClientRectangle, Theme.Line, ButtonBorderStyle.Solid);
            _body.Controls.Add(card);
            return card;
        }

        private static void Inside(Panel card, Control control, int left, int top)
        {
            control.Left = left;
            control.Top = top;
            card.Controls.Add(control);
        }

        /// <summary>A found or missing requirement: a coloured mark, its name and detail.</summary>
        private void Requirement(Panel card, int top, bool good, string name, string detail)
        {
            Inside(card, new Label { Text = good ? "\u2714" : "\u2716", AutoSize = true, ForeColor = good ? Theme.Accent : Color.Firebrick, Font = new Font("Segoe UI Symbol", 11f) }, 14, top);
            Inside(card, new Label { Text = name, AutoSize = true, Font = new Font("Segoe UI Semibold", 9.25f), ForeColor = Theme.Ink }, 42, top + 1);
            Inside(card, new Label { Text = detail, Width = card.Width - 130, Height = 20, ForeColor = Theme.Muted, AutoEllipsis = true }, 112, top + 1);
        }

        private void Show_(int page)
        {
            _page = page;
            _side.Current = _options.Uninstall ? (page == 0 ? 0 : page == 3 ? 1 : 2) : page;
            _body.Controls.Clear();
            _back.Enabled = page == 1 || page == 2;
            _next.Enabled = true;
            _cancel.Enabled = true;
            _next.Text = "Next";
            if (_options.Uninstall) { ShowUninstall(page); return; }
            if (page == 0)
            {
                Heading("Rhino and QGIS, linked", "A live two-way link, with Grasshopper. Test build " + Product.Version + ".");
                Words("Sets up for your Windows account only; no administrator rights are needed. Please close QGIS and Rhino first.", 4, 40);
                var card = Card(52, 78);
                Requirement(card, 14, _found.Qgis.Count > 0 && _found.QgisProblem.Length == 0, "QGIS",
                    _found.Qgis.Count > 0 ? string.Join(", ", _found.Qgis.ToArray()) : "not found");
                Requirement(card, 44, _found.Rhino.Length > 0 && _found.RhinoProblem.Length == 0, "Rhino",
                    _found.Rhino.Length > 0 ? _found.Rhino : "not found");
                var top = 140;
                if (_update != null)
                {
                    var banner = new Panel { Left = 30, Top = top, Width = 490, Height = 80, BackColor = Theme.Card };
                    banner.Controls.Add(new Label { Left = 14, Top = 10, Width = 460, Height = 22, UseMnemonic = false,
                        Text = "Version " + _update.Version + " is available (this setup is " + Product.Version + ").",
                        Font = new Font("Segoe UI Semibold", 10f), ForeColor = Theme.Ink });
                    var fetch = Theme.Button("Download " + _update.Version + " and install that instead", true, 0);
                    fetch.Left = 14; fetch.Top = 40; fetch.Width = 330; fetch.Height = 30;
                    fetch.Click += (s, e) => DownloadUpdate();
                    banner.Controls.Add(fetch);
                    _body.Controls.Add(banner);
                    top += 88;
                }
                if (_options.WaitForPid > 0)
                {
                    Words("Waiting for QGIS to close\u2026 Setup goes on by itself.", top, 24).ForeColor = Theme.Muted;
                    top += 28;
                }
                var notes = _found.Warnings.Concat(new[] { _found.QgisProblem, _found.RhinoProblem }.Where(p => p.Length > 0)).ToArray();
                Words(string.Join("\r\n", notes), top, 60).ForeColor = Color.Firebrick;
                var old = OldCopies.Find(_options);
                if (old.Count > 0)
                {
                    Words("An earlier installation was found. Removing it first gives the cleanest result.", 252, 40, true);
                    var remove = Theme.Button("Remove old installations (" + old.Count + ")\u2026", false, 0);
                    remove.Width = 260;
                    remove.Click += (s, e) => RemoveOld(old);
                    Place(remove, 30, 298);
                }
                _next.Enabled = _options.WaitForPid == 0 && (_options.Force || _found.QgisProblem.Length == 0 || _found.RhinoProblem.Length == 0);
            }
            else if (page == 1)
            {
                Heading("Choose components", "What to install, and for which QGIS profiles");
                _wantQgis.Font = _wantRhino.Font = new Font("Segoe UI Semibold", 10f);
                var qgis = Card(4, 188);
                Inside(qgis, _wantQgis, 14, 10);
                Inside(qgis, new Label { Text = "The link and its QGIS panel. Install into these profiles:", Width = qgis.Width - 56, Height = 20, ForeColor = Theme.Muted }, 34, 38);
                _profiles.SetBounds(34, 62, qgis.Width - 52, 84);
                _profiles.BorderStyle = BorderStyle.FixedSingle;
                qgis.Controls.Add(_profiles);
                Inside(qgis, _wantEnable, 34, 156);
                var rhino = Card(204, 94);
                Inside(rhino, _wantRhino, 14, 10);
                Inside(rhino, new Label
                {
                    Text = _found.RhinoProblem.Length > 0 ? _found.RhinoProblem
                        : "The docked QGIS Link panel in Rhino and the Grasshopper components with their samples. Installed as a Rhino package.",
                    Width = rhino.Width - 56, Height = 44, ForeColor = Theme.Muted,
                }, 34, 40);
                Words("Grasshopper sample files and the uninstaller are always installed.", 312, 20, true);
            }
            else if (page == 2)
            {
                Heading("Ready to install", "Check the choices");
                var lines = new List<string>();
                if (_wantQgis.Checked)
                {
                    lines.Add("QGIS plugin, profile(s): " + string.Join(", ", Chosen().ToArray()));
                    if (_wantEnable.Checked) lines.Add("Switched on in QGIS");
                }
                if (_wantRhino.Checked) lines.Add("Rhino plug-in and Grasshopper components (Rhino package '" + Engine.PackageName + "')");
                lines.Add("Program folder: " + _options.InstallDir);
                lines.Add("Start menu folder and an entry in Settings, Apps");
                Words(string.Join("\r\n\r\n", lines.ToArray()), 18, 240);
                _next.Text = "Install";
                ActiveControl = _next;
            }
            else if (page == 3) { Heading("Installing", "This takes a moment"); ShowWorking(); }
            else Finished("Installed", "Setup could not finish",
                "What to do next\r\n\r\n1.  Open QGIS, then the Rhino.Inside panel, and press Start Rhino.\r\n2.  In Rhino the QGIS Link panel opens by itself (command: RQPanel).\r\n3.  In Grasshopper, started from QGIS, place QGIS Samples (tab QGIS) and right-click it.");
        }

        private void ShowUninstall(int page)
        {
            var record = new Record(_options.InstallDir);
            if (page == 0)
            {
                Heading("Uninstall " + Product.Name, "Removes everything setup installed");
                var lines = new List<string>();
                lines.AddRange(record.Of("qgis").Select(f => "QGIS plugin: " + f));
                if (record.Of("rhino").Any()) lines.Add("Rhino plug-in and Grasshopper components");
                lines.Add("Program folder, Start menu shortcuts and the Settings, Apps entry");
                Words(string.Join("\r\n\r\n", lines.ToArray()), 16, 220);
                Words("Your GeoPackages, .3dm files and Grasshopper definitions stay. Close QGIS and Rhino first.", 280, 40, true);
                _next.Text = "Uninstall";
                _next.Enabled = record.Items.Count > 0;
                _back.Enabled = false;
            }
            else if (page == 3) { Heading("Removing", "This takes a moment"); ShowWorking(); }
            else Finished("Removed", "Not everything could be removed", "Restart Rhino and QGIS if they were opened meanwhile.");
        }

        private void ShowWorking()
        {
            _progress = new ProgressBar { Style = ProgressBarStyle.Marquee, Left = 30, Top = 8, Width = PageWidth - 60, Height = 12 };
            _log = new TextBox { Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, BorderStyle = BorderStyle.FixedSingle, BackColor = Theme.Card, Left = 30, Top = 34, Width = PageWidth - 60, Height = 300 };
            _body.Controls.Add(_progress);
            _body.Controls.Add(_log);
            _back.Enabled = _next.Enabled = _cancel.Enabled = false;
        }

        private void Finished(string good, string bad, string then)
        {
            var failed = _failure.Length > 0;
            Heading(failed ? bad : good, failed ? "See the details below" : Product.Name + " " + Product.Version);
            Words(failed ? _failure : then, 6, failed ? 140 : 130).ForeColor = failed ? Color.Firebrick : Theme.Ink;
            if (_log != null)
            {
                _log.SetBounds(30, 160, PageWidth - 60, 170);
                _body.Controls.Add(_log);
            }
            _back.Enabled = _cancel.Enabled = false;
            _next.Text = "Finish";
        }

        private void Forward()
        {
            if (_page == 4)
            {
                Close();
                return;
            }
            if (!_options.Uninstall && _page == 1)
            {
                if (!_wantQgis.Checked && !_wantRhino.Checked) { Ask("Choose at least one component."); return; }
                if (_wantQgis.Checked && Chosen().Count == 0) { Ask("Choose at least one QGIS profile."); return; }
            }
            var starts = _options.Uninstall ? _page == 0 : _page == 2;
            if (!starts) { Show_(_page + 1); return; }
            var running = _options.IgnoreRunning ? new List<string>() : Engine.Running();
            if (running.Count > 0) { Ask("Close QGIS and Rhino first (running: " + string.Join(", ", running.ToArray()) + ")."); return; }
            Work();
        }

        private void RemoveOld(List<OldItem> old)
        {
            var running = _options.IgnoreRunning ? new List<string>() : Engine.Running();
            if (running.Count > 0) { Ask("Close QGIS and Rhino first (running: " + string.Join(", ", running.ToArray()) + ")."); return; }
            var question = "This removes:\r\n\r\n  " + string.Join("\r\n  ", old.Select(i => i.Text).ToArray())
                + "\r\n\r\nYour GeoPackages, Rhino files, Grasshopper definitions and plugin logs stay. Continue?";
            if (MessageBox.Show(this, question, Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
            Heading("Removing old installations", "This takes a moment");
            _body.Controls.Clear();
            ShowWorking();
            var worker = new BackgroundWorker { WorkerReportsProgress = true };
            worker.DoWork += (s, e) =>
            {
                var problems = OldCopies.Remove(_options, line => worker.ReportProgress(0, line));
                if (problems.Count > 0) throw new InvalidOperationException(string.Join("\r\n", problems.ToArray()));
            };
            worker.ProgressChanged += (s, e) => _log.AppendText((string)e.UserState + Environment.NewLine);
            worker.RunWorkerCompleted += (s, e) =>
            {
                _busy = false;
                Ask(e.Error == null ? "The old installations were removed. You can continue with the new one."
                    : "Not everything could be removed:\r\n" + e.Error.Message);
                BuildChoices();
                Show_(0);
            };
            _busy = true;
            worker.RunWorkerAsync();
        }

        private void Ask(string message) { MessageBox.Show(this, message, Text, MessageBoxButtons.OK, MessageBoxIcon.Information); }

        private void Work()
        {
            _options.InstallQgis = _wantQgis.Checked;
            _options.InstallRhino = _wantRhino.Checked;
            _options.Enable = _wantEnable.Checked;
            var profiles = Chosen();
            Show_(3);
            var worker = new BackgroundWorker { WorkerReportsProgress = true };
            worker.DoWork += (s, e) =>
            {
                Action<string> say = line => worker.ReportProgress(0, line);
                if (_options.Uninstall)
                {
                    var problems = Engine.Uninstall(_options, say);
                    if (problems.Count > 0) throw new InvalidOperationException(string.Join("\r\n", problems.ToArray()));
                }
                else Engine.Install(_options, profiles, say);
            };
            worker.ProgressChanged += (s, e) => _log.AppendText((string)e.UserState + Environment.NewLine);
            worker.RunWorkerCompleted += (s, e) =>
            {
                _busy = false;
                _failure = e.Error == null ? "" : e.Error.Message;
                Show_(4);
            };
            _busy = true;
            worker.RunWorkerAsync();
        }
    }

    internal static class Theme
    {
        public static readonly Color Ink = Color.FromArgb(32, 36, 33), Muted = Color.FromArgb(104, 112, 106),
            Line = Color.FromArgb(222, 226, 222), Card = Color.FromArgb(247, 249, 247),
            Accent = Color.FromArgb(67, 129, 48), AccentHover = Color.FromArgb(54, 108, 38),
            Side = Color.FromArgb(31, 38, 34), SideMuted = Color.FromArgb(142, 156, 147),
            Gold = Color.FromArgb(240, 196, 84);

        public static Button Button(string text, bool primary, int left)
        {
            var button = new Button
            {
                Text = text, Left = left, Top = 454, Width = 96, Height = 32, FlatStyle = FlatStyle.Flat,
                UseVisualStyleBackColor = false, Cursor = Cursors.Hand,
            };
            Action paint = () =>
            {
                button.BackColor = !button.Enabled ? Card : primary ? Accent : Color.White;
                button.ForeColor = !button.Enabled ? SideMuted : primary ? Color.White : Ink;
                button.FlatAppearance.BorderColor = primary && button.Enabled ? Accent : Line;
            };
            button.FlatAppearance.MouseOverBackColor = primary ? AccentHover : Card;
            button.EnabledChanged += (s, e) => paint();
            paint();
            return button;
        }

        /// <summary>The product mark: two linked rings on a green disc.</summary>
        public static void Mark(Graphics g, float x, float y, float size)
        {
            g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            var u = size / 32f;
            using (var back = new SolidBrush(Color.FromArgb(88, 150, 50))) g.FillEllipse(back, x, y, size - 1, size - 1);
            using (var white = new Pen(Color.White, 3f * u)) g.DrawEllipse(white, x + 6 * u, y + 10 * u, 13 * u, 13 * u);
            using (var gold = new Pen(Gold, 3f * u)) g.DrawEllipse(gold, x + 13 * u, y + 9 * u, 13 * u, 13 * u);
        }

        public static Icon AppIcon()
        {
            using (var bitmap = new Bitmap(32, 32))
            {
                using (var g = Graphics.FromImage(bitmap)) Mark(g, 0, 0, 32);
                return Icon.FromHandle(bitmap.GetHicon());
            }
        }
    }

    /// <summary>The dark column at the left: the product and where in setup one is.</summary>
    internal sealed class SideBar : Control
    {
        public string[] Steps = new string[0];
        public string Version = "";
        private int _current;
        public int Current { get { return _current; } set { _current = value; Invalidate(); } }

        public SideBar() { DoubleBuffered = true; }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            g.Clear(Theme.Side);
            Theme.Mark(g, 26, 28, 44);
            g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.ClearTypeGridFit;
            using (var name = new Font("Segoe UI Semibold", 13f))
            using (var small = new Font("Segoe UI", 9f))
            using (var step = new Font("Segoe UI", 10f))
            using (var bold = new Font("Segoe UI Semibold", 10f))
            using (var muted = new SolidBrush(Theme.SideMuted))
            {
                g.DrawString("Rhino.Inside", name, Brushes.White, 22, 84);
                g.DrawString("QGIS", name, Brushes.White, 22, 106);
                var top = 168f;
                for (var i = 0; i < Steps.Length; i++, top += 34)
                {
                    var done = i < _current;
                    var here = i == _current;
                    using (var dot = new SolidBrush(here ? Theme.Gold : done ? Theme.Accent : Color.FromArgb(70, 82, 74)))
                        g.FillEllipse(dot, 28, top + 5, 9, 9);
                    g.DrawString(Steps[i], here ? bold : step, here || done ? Brushes.White : muted, 48, top);
                }
                g.DrawString("Version " + Version, small, muted, 22, Height - 34);
            }
        }
    }

    internal static class Program
    {
        /// <summary>Exit codes: 0 done, 1 failed, 2 unsupported machine, 3 QGIS or Rhino running, 4 bad switches.</summary>
        /// <summary>For tests: 0 a newer release was found (and downloaded and verified when asked), 5 none, 6 unusable.</summary>
        private static int UpdateProbe(Options options)
        {
            Action<string> say = line => { if (options.Log != null) File.AppendAllText(options.Log, line + Environment.NewLine, Encoding.UTF8); };
            var local = options.UpdateUrl != Updates.LatestRelease;
            var release = Updates.Check(options.CurrentVersion, options.UpdateUrl, local);
            if (release == null) { say("no newer version"); return 5; }
            say("newer " + release.Version);
            if (options.FetchUpdate == null) return 0;
            try { say("saved " + Updates.Download(release, options.FetchUpdate, local, null)); return 0; }
            catch (Exception error) { say("refused: " + error.Message); return 6; }
        }

        [STAThread]
        private static int Main(string[] args)
        {
            Options options;
            try { options = Options.Parse(args); }
            catch (Exception error)
            {
                if (!args.Any(x => x.Equals("/silent", StringComparison.OrdinalIgnoreCase)))
                    MessageBox.Show(error.Message, Product.Name);
                return 4;
            }
            if (options.CheckUpdate || options.FetchUpdate != null)
                return UpdateProbe(options);
            if (!options.Silent)
            {
                Application.EnableVisualStyles();
                var window = new Wizard(options);
                if (options.Screenshot != null)
                {
                    window.Show();
                    Application.DoEvents();
                    using (var picture = new Bitmap(window.Width, window.Height))
                    {
                        window.DrawToBitmap(picture, new Rectangle(0, 0, window.Width, window.Height));
                        picture.Save(options.Screenshot, System.Drawing.Imaging.ImageFormat.Png);
                    }
                    return 0;
                }
                Application.Run(window);
                return 0;
            }
            Action<string> say = line =>
            {
                if (options.Log != null) File.AppendAllText(options.Log, line + Environment.NewLine, Encoding.UTF8);
            };
            try
            {
                if (!options.IgnoreRunning && Engine.Running().Count > 0)
                {
                    say("QGIS or Rhino is running.");
                    return 3;
                }
                if (options.Uninstall) return Engine.Uninstall(options, say).Count == 0 ? 0 : 1;
                if (options.RemoveOld) return OldCopies.Remove(options, say).Count == 0 ? 0 : 1;
                var found = Detection.Run();
                var blocking = new List<string>();
                if (options.InstallQgis && found.QgisProblem.Length > 0) blocking.Add(found.QgisProblem);
                if (options.InstallRhino && found.RhinoProblem.Length > 0) blocking.Add(found.RhinoProblem);
                foreach (var line in found.Warnings.Concat(blocking)) say(line);
                if (blocking.Count > 0 && !options.Force) return 2;
                var profiles = options.Profiles.Count > 0 ? options.Profiles : new List<string> { "default" };
                if (options.Clean && OldCopies.Remove(options, say).Count > 0) return 1;
                Engine.Install(options, profiles, say);
                return 0;
            }
            catch (Exception error)
            {
                say("Failed: " + error.Message);
                return 1;
            }
        }
    }
}
