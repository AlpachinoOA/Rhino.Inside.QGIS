// Looks for a newer release of this setup program and fetches it safely.
// Only GitHub's own hosts over https are used (a loopback address only when a test names one),
// and a file is kept only when its size and SHA-256 are the ones GitHub published.
using System;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

namespace RhinoQgisSetup
{
    internal sealed class NewerRelease
    {
        public string Version = "", Url = "", Sha256 = "";
        public long Size;
    }

    internal static class Updates
    {
        public const string LatestRelease = "https://api.github.com/repos/AlpachinoOA/Rhino.Inside.QGIS/releases/latest";
        private const long MaximumSize = 200L * 1024 * 1024;
        private static readonly string[] Hosts =
            { "github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com" };

        public static bool Trusted(string url, bool allowLocal)
        {
            Uri address;
            if (!Uri.TryCreate(url, UriKind.Absolute, out address)) return false;
            if (allowLocal && address.IsLoopback) return true;
            return address.Scheme == Uri.UriSchemeHttps && Hosts.Contains(address.Host.ToLowerInvariant());
        }

        /// <summary>A version as four numbers, so that 0.2.1 and 0.2.1.0 are the same; null when it is not one.</summary>
        public static Version Number(string text)
        {
            var match = Regex.Match(text ?? "", @"^\s*v?(\d+(\.\d+){1,3})");
            Version version;
            if (!match.Success || !Version.TryParse(match.Groups[1].Value, out version)) return null;
            return new Version(version.Major, version.Minor, Math.Max(version.Build, 0), Math.Max(version.Revision, 0));
        }

        /// <summary>The newer release's setup program, or null (nothing newer, offline, or not safe to use).</summary>
        public static NewerRelease Check(string current, string url, bool allowLocal)
        {
            try
            {
                ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;  // TLS 1.2
                var request = (HttpWebRequest)WebRequest.Create(url);
                request.UserAgent = "RhinoInsideQGIS-Setup";
                request.Accept = "application/vnd.github+json";
                request.Timeout = 6000;
                request.ReadWriteTimeout = 6000;
                using (var response = request.GetResponse())
                using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                {
                    var text = reader.ReadToEnd();
                    return text.Length > 2000000 ? null : FromJson(text, current, allowLocal);
                }
            }
            catch (Exception) { return null; }
        }

        public static NewerRelease FromJson(string json, string current, bool allowLocal)
        {
            if (Regex.IsMatch(json, "\"draft\"\\s*:\\s*true") || Regex.IsMatch(json, "\"prerelease\"\\s*:\\s*true")) return null;
            var tag = Regex.Match(json, "\"tag_name\"\\s*:\\s*\"v?([0-9.]+)\"");
            if (!tag.Success) return null;
            var latest = Number(tag.Groups[1].Value);
            var mine = Number(current);
            if (latest == null || mine == null || latest <= mine) return null;
            // one asset: its name, size, SHA-256 and address, with no other asset's name in between
            const string Gap = "(?:(?!\"name\"\\s*:).)*?";
            var asset = Regex.Match(json, "\"name\"\\s*:\\s*\"(RhinoInsideQGIS-Setup-([0-9.]+)\\.exe)\"" + Gap
                + "\"size\"\\s*:\\s*(\\d+)" + Gap + "\"digest\"\\s*:\\s*\"sha256:([0-9a-fA-F]{64})\"" + Gap
                + "\"browser_download_url\"\\s*:\\s*\"([^\"]+)\"", RegexOptions.Singleline);
            if (!asset.Success) return null;
            long size;
            var named = Number(asset.Groups[2].Value);
            var url = asset.Groups[5].Value;
            if (!long.TryParse(asset.Groups[3].Value, out size) || size <= 0 || size > MaximumSize) return null;
            if (named == null || named != latest || !Trusted(url, allowLocal)) return null;
            return new NewerRelease { Version = latest.ToString(3), Url = url, Sha256 = asset.Groups[4].Value.ToLowerInvariant(), Size = size };
        }

        /// <summary>Saves the setup program into the folder and checks it. Throws, and leaves nothing, when anything is off.</summary>
        public static string Download(NewerRelease release, string folder, bool allowLocal, Action<long> progress)
        {
            if (!Trusted(release.Url, allowLocal)) throw new InvalidOperationException("The download address is not one of GitHub's.");
            Directory.CreateDirectory(folder);
            var target = Path.Combine(folder, "RhinoInsideQGIS-Setup-" + release.Version + ".exe");
            var partial = target + ".partial";
            try
            {
                ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;
                var request = (HttpWebRequest)WebRequest.Create(release.Url);
                request.UserAgent = "RhinoInsideQGIS-Setup";
                request.Timeout = 20000;
                request.ReadWriteTimeout = 20000;
                using (var response = request.GetResponse())
                {
                    if (!Trusted(response.ResponseUri.ToString(), allowLocal))
                        throw new InvalidOperationException("The download was sent somewhere that is not GitHub.");
                    using (var input = response.GetResponseStream())
                    using (var output = File.Create(partial))
                    {
                        var buffer = new byte[1 << 16];
                        long done = 0;
                        int read;
                        while ((read = input.Read(buffer, 0, buffer.Length)) > 0)
                        {
                            done += read;
                            if (done > release.Size) throw new InvalidOperationException("The download is larger than GitHub says.");
                            output.Write(buffer, 0, read);
                            if (progress != null) progress(done);
                        }
                    }
                }
                if (new FileInfo(partial).Length != release.Size || Hash(partial) != release.Sha256)
                    throw new InvalidOperationException("The downloaded file does not match GitHub's checksum, so it was not used.");
                if (File.Exists(target)) File.Delete(target);
                File.Move(partial, target);
                return target;
            }
            catch
            {
                try { if (File.Exists(partial)) File.Delete(partial); } catch (IOException) { }
                throw;
            }
        }

        public static string Hash(string path)
        {
            using (var stream = File.OpenRead(path))
            using (var sha = SHA256.Create())
                return string.Concat(sha.ComputeHash(stream).Select(b => b.ToString("x2")).ToArray());
        }
    }
}
