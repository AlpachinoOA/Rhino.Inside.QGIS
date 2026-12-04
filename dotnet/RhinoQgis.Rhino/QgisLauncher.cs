using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;

namespace RhinoQgis
{
    /// <summary>Starts QGIS from Rhino, so the two can be used from either side.</summary>
    public static class QgisLauncher
    {
        /// <summary>The launcher script of the newest QGIS found (Program Files, or an OSGeo4W install), or null.</summary>
        public static string? Find()
        {
            var roots = new List<string>();
            foreach (var variable in new[] { "ProgramW6432", "ProgramFiles" })
            {
                var folder = Environment.GetEnvironmentVariable(variable);
                if (!string.IsNullOrEmpty(folder) && !roots.Contains(folder)) roots.Add(folder);
            }
            var found = new List<(Version version, string path)>();
            foreach (var root in roots)
            {
                if (!Directory.Exists(root)) continue;
                foreach (var folder in Directory.GetDirectories(root, "QGIS *"))
                {
                    var match = Regex.Match(Path.GetFileName(folder), @"QGIS (\d+\.\d+(\.\d+)?)");
                    if (!match.Success || !Version.TryParse(match.Groups[1].Value, out var version)) continue;
                    foreach (var name in new[] { "qgis-ltr.bat", "qgis.bat" })
                    {
                        var script = Path.Combine(folder, "bin", name);
                        if (File.Exists(script)) { found.Add((version, script)); break; }
                    }
                }
            }
            foreach (var script in new[] { @"C:\OSGeo4Win\qgis-ltr.bat", @"C:\OSGeo4Win\qgis.bat" })
                if (File.Exists(script)) found.Add((new Version(0, 0), script));
            return found.OrderByDescending(f => f.version).Select(f => f.path).FirstOrDefault();
        }

        /// <summary>Starts QGIS, with the given files loaded as layers. The script sets up QGIS's own environment.</summary>
        public static void Start(string script, IEnumerable<string> files)
        {
            var arguments = "/c \"\"" + script + "\"" + string.Concat(files.Select(f => " \"" + f + "\"")) + "\"";
            Process.Start(new ProcessStartInfo("cmd.exe", arguments)
            {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Path.GetDirectoryName(script) ?? "",
            });
        }
    }
}
