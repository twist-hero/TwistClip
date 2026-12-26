// Putting a copy of TwistClip on the PC and taking it off again. No windows here.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using Microsoft.Win32;

namespace TwistClip
{
    /// <summary>A problem the person can do something about. The message is shown as it is.</summary>
    public class Trouble : Exception { public Trouble(string message) : base(message) { } }

    public class Options
    {
        public string Folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "TwistClip");
        public string Desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        public string Menu = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
        public bool Register = true; // list it under Installed apps in Windows
        public bool DesktopIcon = true;
    }

    public static class Copy
    {
        public const string Marker = ".twistclip-installed";
        const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\TwistClip";
        const string Runtime = "runtime";

        /// <summary>The folder TwistClip gets, so it never mixes with files that are already there.</summary>
        public static string Own(string folder)
        {
            folder = Path.GetFullPath(folder);
            bool mine = File.Exists(Path.Combine(folder, Marker));
            bool empty = !Directory.Exists(folder) || Directory.GetFileSystemEntries(folder).Length == 0;
            return mine || empty ? folder : Path.Combine(folder, "TwistClip");
        }

        public static void Install(Func<Stream> package, Options o, Action<double, string> tell, Func<bool> stop)
        {
            string dir = Own(o.Folder), fresh = Path.Combine(dir, ".new"), old = Path.Combine(dir, ".old");
            if (dir.Length > 120) throw new Trouble("That folder's name is too long for Windows. Choose a shorter one.");
            if (Directory.Exists(dir) && !File.Exists(Path.Combine(dir, Marker)) && Directory.GetFileSystemEntries(dir).Length > 0)
                throw new Trouble("The folder " + dir + " already has other files in it. Choose another folder.");
            bool newFolder = !Directory.Exists(dir);
            List<string> moved = new List<string>(), placed = new List<string>();
            try
            {
                tell(0, "Getting ready");
                Quit(dir);
                Directory.CreateDirectory(dir);
                Wipe(fresh); Wipe(old);
                Unpack(package, dir, fresh, tell, stop);
                if (stop()) throw new OperationCanceledException();

                tell(0.97, "Finishing");
                Directory.CreateDirectory(old);
                bool sameParts = Same(Path.Combine(fresh, Runtime, "parts.txt"), Path.Combine(dir, Runtime, "parts.txt"));
                List<string> names = new List<string>();
                foreach (string from in Directory.GetFileSystemEntries(fresh))
                {
                    string name = Path.GetFileName(from), to = Path.Combine(dir, name);
                    names.Add(name);
                    // Keep Python and ffmpeg when they are the same: extra parts the person added live in there.
                    if (name == Runtime && sameParts) continue;
                    if (File.Exists(to) || Directory.Exists(to)) { Move(to, Path.Combine(old, name)); moved.Add(name); }
                    Move(from, to); placed.Add(name);
                }
                Wipe(fresh);

                string desktop = Path.Combine(o.Desktop, "TwistClip.lnk"), menu = Path.Combine(o.Menu, "TwistClip.lnk"), away = Path.Combine(o.Menu, "Uninstall TwistClip.lnk");
                Link(menu, dir);
                Link(away, dir, Uninstaller, "Take TwistClip off this computer");
                if (o.DesktopIcon) Link(desktop, dir);
                List<string> note = new List<string>();
                note.Add("menu=" + menu);
                note.Add("menu=" + away);
                note.Add("desktop=" + desktop);
                note.Add("register=" + (o.Register ? "1" : "0"));
                foreach (string name in names) note.Add("item=" + name);
                File.WriteAllLines(Path.Combine(dir, Marker), note.ToArray(), new UTF8Encoding(false));
                if (o.Register) Register(dir);
            }
            catch (Exception e)
            {
                foreach (string name in placed) try { Drop(Path.Combine(dir, name)); } catch { }
                foreach (string name in moved) try { Move(Path.Combine(old, name), Path.Combine(dir, name)); } catch { }
                try { Wipe(fresh); } catch { }
                if (moved.Count == 0) try { Wipe(old); } catch { }
                if (newFolder) try { Directory.Delete(dir); } catch { }
                if (e is UnauthorizedAccessException) throw new Trouble("Windows did not allow writing to " + dir + ". Close TwistClip if it is open, or choose another folder.");
                throw;
            }
            try { Wipe(old); } catch { } // a leftover here does no harm and goes next time
            tell(1, "Done");
        }

        static void Unpack(Func<Stream> package, string dir, string fresh, Action<double, string> tell, Func<bool> stop)
        {
            using (Stream s = package())
            using (ZipArchive zip = new ZipArchive(s, ZipArchiveMode.Read))
            {
                long all = 0, done = 0;
                foreach (ZipArchiveEntry e in zip.Entries) all += e.Length;
                long free = new DriveInfo(Path.GetPathRoot(dir)).AvailableFreeSpace;
                if (free < all + 200L * 1024 * 1024)
                    throw new Trouble("There is not enough free space. TwistClip needs about " + Size(all + 200L * 1024 * 1024) + ", and " + Path.GetPathRoot(dir) + " has " + Size(free) + ".");
                string inside = fresh.TrimEnd('\\') + "\\";
                byte[] part = new byte[1 << 17];
                int last = -1;
                foreach (ZipArchiveEntry e in zip.Entries)
                {
                    string to = Path.GetFullPath(Path.Combine(fresh, e.FullName));
                    if (!to.StartsWith(inside, StringComparison.OrdinalIgnoreCase)) throw new Trouble("This setup file is damaged. Download it again.");
                    if (e.FullName.EndsWith("/")) { Directory.CreateDirectory(to); continue; }
                    Directory.CreateDirectory(Path.GetDirectoryName(to));
                    using (Stream from = e.Open())
                    using (FileStream file = File.Create(to))
                    {
                        int n;
                        while ((n = from.Read(part, 0, part.Length)) > 0)
                        {
                            if (stop()) throw new OperationCanceledException();
                            file.Write(part, 0, n);
                            done += n;
                            int now = (int)(done * 300 / Math.Max(1, all));
                            if (now != last) { last = now; tell(0.95 * done / Math.Max(1, all), Part(e.FullName)); }
                        }
                    }
                    try { File.SetLastWriteTime(to, e.LastWriteTime.LocalDateTime); } catch { }
                }
            }
        }

        static string Part(string name)
        {
            if (name.StartsWith("runtime/ffmpeg/")) return "Copying the video tools";
            if (name.StartsWith("runtime/")) return "Copying the engine";
            return "Copying TwistClip";
        }

        /// <summary>Take TwistClip off. Only removes what the setup put there.</summary>
        public static void Remove(string dir)
        {
            string marker = Path.Combine(dir, Marker);
            if (!File.Exists(marker)) throw new Trouble("TwistClip was not found in " + dir + ".");
            Quit(dir);
            List<string> items = new List<string>(), links = new List<string>();
            bool registered = false;
            foreach (string line in File.ReadAllLines(marker))
            {
                int at = line.IndexOf('=');
                if (at < 0) continue;
                string what = line.Substring(0, at), value = line.Substring(at + 1);
                if (what == "item" && value.Length > 0 && value == Path.GetFileName(value) && value != "." && value != "..") items.Add(value);
                if (what == "menu" || what == "desktop") links.Add(value);
                if (what == "register") registered = value == "1";
            }
            // The program first: if a file is in use, nothing else has changed yet.
            items.Remove(Program);
            items.Insert(0, Program);
            try { foreach (string item in items) Drop(Path.Combine(dir, item)); }
            catch (Exception e)
            {
                if (e is IOException || e is UnauthorizedAccessException) throw new Trouble("Some files are still in use. Close TwistClip, then try again.");
                throw;
            }
            foreach (string extra in new string[] { ".new", ".old", ".twistclip-version", "twistclip.egg-info", "apps.twistclip-old", "twistclip.twistclip-old" })
                try { Drop(Path.Combine(dir, extra)); } catch { }
            foreach (string link in links)
                try { if (link.EndsWith("TwistClip.lnk") && File.Exists(link) && LeadsTo(link, dir)) File.Delete(link); } catch { }
            if (registered) try { Registry.CurrentUser.DeleteSubKeyTree(Key, false); } catch { }
            File.Delete(marker);
            try { Directory.Delete(dir); } catch { } // stays when the person keeps files of their own in it
        }

        public const string Program = "TwistClip.exe", Uninstaller = "Uninstall.exe";

        /// <summary>The same for every program that belongs to one folder, so they can find each other.</summary>
        public static string Tag(string dir)
        {
            using (SHA256 sha = SHA256.Create())
                return "Local\\TwistClip-" + BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(Path.GetFullPath(dir).TrimEnd('\\').ToLowerInvariant())), 0, 8).Replace("-", "");
        }

        /// <summary>Close the TwistClip that runs from this folder, if there is one.</summary>
        static void Quit(string dir)
        {
            string tag = Tag(dir);
            EventWaitHandle ask;
            if (!EventWaitHandle.TryOpenExisting(tag + "-quit", out ask)) return;
            using (ask) ask.Set();
            for (int i = 0; i < 100; i++)
            {
                Mutex m;
                if (!Mutex.TryOpenExisting(tag, out m)) { Thread.Sleep(500); return; }
                m.Dispose();
                Thread.Sleep(100);
            }
            throw new Trouble("TwistClip is still open. Close it, then try again.");
        }

        public static void DesktopIcon(Options o, bool wanted)
        {
            string link = Path.Combine(o.Desktop, "TwistClip.lnk"), dir = Own(o.Folder);
            if (wanted) Link(link, dir);
            else if (File.Exists(link) && LeadsTo(link, dir)) File.Delete(link);
        }

        static void Register(string dir)
        {
            using (RegistryKey k = Registry.CurrentUser.CreateSubKey(Key))
            {
                string exe = Path.Combine(dir, Program);
                k.SetValue("DisplayName", "TwistClip");
                k.SetValue("DisplayIcon", exe);
                k.SetValue("Publisher", "TwistClip");
                k.SetValue("URLInfoAbout", "https://twistclip.site");
                k.SetValue("InstallLocation", dir);
                k.SetValue("UninstallString", "\"" + exe + "\" /uninstall");
                k.SetValue("QuietUninstallString", "\"" + exe + "\" /uninstall /quiet");
                k.SetValue("NoModify", 1); k.SetValue("NoRepair", 1);
                long size = 0;
                foreach (string f in Directory.GetFiles(dir, "*", SearchOption.AllDirectories)) size += new FileInfo(f).Length;
                k.SetValue("EstimatedSize", (int)(size / 1024));
            }
        }

        // ---- small helpers ------------------------------------------------ //

        static bool Same(string a, string b) { return File.Exists(a) && File.Exists(b) && File.ReadAllText(a) == File.ReadAllText(b); }

        static void Move(string from, string to)
        {
            // A virus scanner can hold a new file for a moment.
            for (int i = 0; ; i++)
            {
                try { if (Directory.Exists(from)) Directory.Move(from, to); else File.Move(from, to); return; }
                catch (Exception e) { if (i >= 20 || !(e is IOException || e is UnauthorizedAccessException)) throw; Thread.Sleep(250); }
            }
        }

        static void Wipe(string dir) { if (Directory.Exists(dir)) Drop(dir); }

        static void Drop(string path)
        {
            if (File.Exists(path))
            {
                for (int i = 0; ; i++)
                {
                    try { File.SetAttributes(path, FileAttributes.Normal); File.Delete(path); return; }
                    catch (Exception e) { if (i >= 12 || !(e is IOException || e is UnauthorizedAccessException)) throw; Thread.Sleep(250); }
                }
            }
            if (!Directory.Exists(path)) return;
            // Never follow a link out of the folder.
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0)
            {
                foreach (string f in Directory.GetFiles(path)) Drop(f);
                foreach (string d in Directory.GetDirectories(path)) Drop(d);
            }
            for (int i = 0; ; i++)
            {
                try { Directory.Delete(path); return; }
                catch (IOException) { if (i >= 12) throw; Thread.Sleep(250); }
            }
        }

        public static string Size(long bytes)
        {
            double mb = bytes / 1048576.0;
            return mb >= 1000 ? (mb / 1024).ToString("0.0") + " GB" : Math.Max(1, Math.Round(mb)).ToString("0") + " MB";
        }

        static void Link(string file, string dir) { Link(file, dir, Program, "Turn long videos into short clips"); }

        static void Link(string file, string dir, string program, string about)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(file));
            IShellLinkW link = (IShellLinkW)new ShellLink();
            link.SetPath(Path.Combine(dir, program));
            link.SetWorkingDirectory(dir);
            link.SetDescription(about);
            ((IPersistFile)link).Save(file, true);
        }

        static bool LeadsTo(string file, string dir)
        {
            IShellLinkW link = (IShellLinkW)new ShellLink();
            ((IPersistFile)link).Load(file, 0);
            StringBuilder path = new StringBuilder(1024);
            link.GetPath(path, path.Capacity, IntPtr.Zero, 4);
            foreach (string program in new string[] { Program, Uninstaller })
                if (string.Equals(path.ToString(), Path.Combine(dir, program), StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }

        [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
        class ShellLink { }

        [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
        interface IShellLinkW
        {
            void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder file, int max, IntPtr data, int flags);
            void GetIDList(out IntPtr list);
            void SetIDList(IntPtr list);
            void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder text, int max);
            void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string text);
            void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder dir, int max);
            void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string dir);
            void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder args, int max);
            void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string args);
            void GetHotkey(out short key);
            void SetHotkey(short key);
            void GetShowCmd(out int show);
            void SetShowCmd(int show);
            void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder path, int max, out int icon);
            void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string path, int icon);
            void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string path, int reserved);
            void Resolve(IntPtr window, int flags);
            void SetPath([MarshalAs(UnmanagedType.LPWStr)] string file);
        }
    }
}
