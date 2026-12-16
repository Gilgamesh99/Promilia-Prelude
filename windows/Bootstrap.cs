using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

#if PORTABLE
[assembly: AssemblyTitle("星原序曲 · 便携启动器")]
[assembly: AssemblyDescription("校验并准备随附的运行文件，启动星原序曲。")]
#else
[assembly: AssemblyTitle("星原序曲 · 启动器")]
[assembly: AssemblyDescription("使用同目录下的运行文件启动星原序曲。")]
#endif

internal static class Bootstrap
{
    private const string Core = @"runtime\PromiliaCore.exe";

    private static string DataHome()
    {
        string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (String.IsNullOrWhiteSpace(local) || !Path.IsPathRooted(local))
            local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string beside = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "PromiliaPreludeData");
        if (String.IsNullOrEmpty(local)) return beside;
        string home = Path.GetFullPath(Path.Combine(local, "PromiliaPrelude"));
        // Keep using an existing profile. A temporary failure must not make
        // saved accounts appear to have been deleted.
        if (File.Exists(Path.Combine(home, "prelude.sqlite3"))) return home;
        if (File.Exists(Path.Combine(beside, "prelude.sqlite3"))) return beside;
        try
        {
            Directory.CreateDirectory(home);
            string probe = Path.Combine(home, Guid.NewGuid().ToString("N") + ".tmp");
            using (new FileStream(probe, FileMode.CreateNew, FileAccess.Write, FileShare.None,
                                  4096, FileOptions.DeleteOnClose)) { }
            return home;
        }
        catch (UnauthorizedAccessException) { return beside; }
        catch (IOException) { return beside; }
    }

#if PORTABLE
    private static Stream Resource(string name)
    {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }

    private static string Hash(Stream stream, byte[] buffer)
    {
        using (var sha = new SHA256Cng())
        {
            int count;
            while ((count = stream.Read(buffer, 0, buffer.Length)) > 0)
                sha.TransformBlock(buffer, 0, count, buffer, 0);
            sha.TransformFinalBlock(buffer, 0, 0);
            return BitConverter.ToString(sha.Hash).Replace("-", "").ToLowerInvariant();
        }
    }

    // The manifest is embedded in this executable. Never load programs from a
    // partially extracted cache or trust a checksum supplied by the cache itself.
    private static bool Verified(string root, Dictionary<string, string> files)
    {
        if (!Directory.Exists(root)) return false;
        var buffer = new byte[256 * 1024];
        var folders = new Stack<string>();
        folders.Push(root);
        int count = 0;
        while (folders.Count != 0)
        {
            string dir = folders.Pop();
            if ((File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0) return false;
            foreach (string path in Directory.EnumerateFileSystemEntries(dir))
            {
                var attr = File.GetAttributes(path);
                if ((attr & FileAttributes.ReparsePoint) != 0) return false;
                if ((attr & FileAttributes.Directory) != 0) { folders.Push(path); continue; }
                string expected;
                if (!files.TryGetValue(path.Substring(root.Length + 1), out expected)) return false;
                using (var source = File.OpenRead(path))
                    if (Hash(source, buffer) != expected) return false;
                count++;
            }
        }
        return count == files.Count;
    }

    private static string Prepare(string home)
    {
        string id;
        using (var stream = Resource("manifest")) id = Hash(stream, new byte[16384]).Substring(0, 24);
        var files = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        using (var reader = new StreamReader(Resource("manifest"), Encoding.UTF8))
        {
            string row;
            while ((row = reader.ReadLine()) != null)
                files.Add(row.Substring(66).Replace('/', Path.DirectorySeparatorChar), row.Substring(0, 64));
        }
        string cache = Path.Combine(home, "Runtime");
        Directory.CreateDirectory(cache);
        string target = Path.Combine(cache, id);
        using (var gate = new Mutex(false, "PromiliaPrelude-" + id))
        {
            try
            {
                if (!gate.WaitOne(TimeSpan.FromMinutes(2))) throw new TimeoutException("另一窗口仍在准备运行文件。");
            }
            catch (AbandonedMutexException) { }
            try
            {
                if (Verified(target, files)) return target;
                string stage = target + ".new-" + Guid.NewGuid().ToString("N");
                Directory.CreateDirectory(stage);
                try
                {
                    using (var zip = new ZipArchive(Resource("payload"), ZipArchiveMode.Read))
                    {
                        foreach (var entry in zip.Entries)
                        {
                            string name = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                            string path = Path.GetFullPath(Path.Combine(stage, name));
                            if (!files.ContainsKey(name) || !path.StartsWith(stage + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                                throw new InvalidDataException("运行文件路径无效。");
                            Directory.CreateDirectory(Path.GetDirectoryName(path));
                            using (var input = entry.Open())
                            using (var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                                input.CopyTo(output);
                        }
                    }
                    if (!Verified(stage, files)) throw new InvalidDataException("程序文件校验失败，请重新下载便携版。");
                    // Keep unknown or modified files for inspection. Never merge two builds.
                    if (Directory.Exists(target)) Directory.Move(target, target + ".old-" + Guid.NewGuid().ToString("N"));
                    Directory.Move(stage, target);
                    return target;
                }
                finally
                {
                    if (Directory.Exists(stage)) Directory.Delete(stage, true);
                }
            }
            finally { gate.ReleaseMutex(); }
        }
    }
#endif

    // ProcessStartInfo.ArgumentList is unavailable on .NET Framework. Double
    // backslashes only before quotes and at the end of a quoted argument.
    private static string Quote(string arg)
    {
        var result = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in arg)
        {
            if (c == '\\') { slashes++; continue; }
            result.Append('\\', c == '"' ? 2 * slashes + 1 : slashes).Append(c);
            slashes = 0;
        }
        return result.Append('\\', 2 * slashes).Append('"').ToString();
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            bool custom = Array.Exists(args, arg => arg == "--data-dir" || arg.StartsWith("--data-dir=", StringComparison.Ordinal));
            string home = custom ? null : DataHome();
#if PORTABLE
            string root = Prepare(home ?? DataHome());
#else
            string root = AppDomain.CurrentDomain.BaseDirectory;
#endif
            string exe = Path.Combine(root, Core);
            if (!File.Exists(exe)) throw new FileNotFoundException("缺少运行文件。请完整解压启动器压缩包，并保留同级的 runtime 文件夹。");
            string arguments = String.Join(" ", Array.ConvertAll(args, Quote));
            if (!custom) arguments = "--data-dir " + Quote(home) + " " + arguments;
            var info = new ProcessStartInfo(exe, arguments) { UseShellExecute = false };
            using (var process = Process.Start(info))
            {
                if (Array.IndexOf(args, "--no-browser") < 0 && Array.IndexOf(args, "--version") < 0) return 0;
                process.WaitForExit();
                return process.ExitCode;
            }
        }
        catch (Exception e)
        {
            MessageBox.Show("启动失败。" + e.Message, "星原序曲", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
