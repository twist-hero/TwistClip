// TwistClip.exe: starts TwistClip, stays open while it runs, and removes it when asked.
// Uninstall.exe is the same program: under that name it goes straight to removing.
// The real work is in scripts\start.ps1, so new versions reach it without a new setup file.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows;

namespace TwistClip
{
    static class Launcher
    {
        static readonly string home = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        static readonly List<string> said = new List<string>();
        static Shell shell;
        static Process engine;
        static IntPtr job;
        static string address = "", extra = "";
        static bool leaving;
        static int run;

        [STAThread]
        static int Main(string[] args)
        {
            bool quiet = false; string remove = null;
            StringBuilder pass = new StringBuilder();
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i].ToLowerInvariant();
                if (a == "/quiet") quiet = true;
                else if (a == "/uninstall") remove = "";
                else if (a == "/remove" && i + 1 < args.Length) remove = args[++i];
                // For tests: the same choices start.ps1 has.
                else if (Regex.IsMatch(args[i], "^(-Port|-NoBrowser|-SkipUpdate|[0-9]{2,5})$")) pass.Append(' ').Append(args[i]);
            }
            extra = pass.ToString();
            if (remove == null && Path.GetFileName(Remover.Me).Equals(Copy.Uninstaller, StringComparison.OrdinalIgnoreCase)) remove = "";
            if (remove != null) return Remover.Main(remove, home, quiet);

            string tag = Copy.Tag(home);
            bool first;
            using (Mutex one = new Mutex(true, tag, out first))
            using (EventWaitHandle show = new EventWaitHandle(false, EventResetMode.AutoReset, tag + "-show"))
            using (EventWaitHandle quit = new EventWaitHandle(false, EventResetMode.AutoReset, tag + "-quit"))
            {
                if (!first) { show.Set(); return 0; }
                Application app = new Application();
                shell = new Shell("TwistClip");
                shell.MayClose = MayClose;
                Thread ears = new Thread(delegate()
                {
                    while (true)
                    {
                        int heard = WaitHandle.WaitAny(new WaitHandle[] { show, quit });
                        shell.Window.Dispatcher.BeginInvoke(new Action(delegate { if (heard == 1) Leave(); else Again(); }));
                    }
                });
                ears.IsBackground = true;
                ears.Start();
                Begin();
                app.SessionEnding += delegate { Leave(); };
                app.Run(shell.Window);
                Stop();
                GC.KeepAlive(one);
            }
            return 0;
        }

        // ---- starting ------------------------------------------------------ //

        static void Begin()
        {
            int mine = ++run;
            lock (said) said.Clear();
            address = "";
            shell.Progress(0, false);
            shell.Creep(0.9, 14);
            shell.Say("Opening TwistClip", "This takes a few seconds.", null, null, null);
            try
            {
                string script = Path.Combine(home, "scripts", "start.ps1");
                if (!File.Exists(script)) { Failed("Some of TwistClip's files are missing. Install it again with the setup file from twistclip.site."); return; }
                ProcessStartInfo i = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"),
                    "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + script + "\" -NoPause" + extra);
                i.WorkingDirectory = home;
                i.UseShellExecute = false; i.CreateNoWindow = true;
                i.EnvironmentVariables["TWISTCLIP_WINDOW"] = "1";
                i.RedirectStandardOutput = true; i.RedirectStandardError = true;
                i.StandardOutputEncoding = Encoding.UTF8; i.StandardErrorEncoding = Encoding.UTF8;
                engine = new Process { StartInfo = i, EnableRaisingEvents = true };
                engine.OutputDataReceived += delegate(object o, DataReceivedEventArgs e) { Heard(mine, e.Data); };
                engine.ErrorDataReceived += delegate(object o, DataReceivedEventArgs e) { Heard(mine, e.Data); };
                engine.Exited += delegate { shell.Window.Dispatcher.BeginInvoke(new Action(delegate { if (mine == run) Ended(); })); };
                job = Together();
                engine.Start();
                AssignProcessToJobObject(job, engine.Handle);
                engine.BeginOutputReadLine(); engine.BeginErrorReadLine();
            }
            catch (Exception e) { Failed("Windows said: " + e.Message); }
        }

        static void Heard(int mine, string line)
        {
            if (string.IsNullOrEmpty(line) || line.Trim().Length == 0) return;
            lock (said) { said.Add(line.TrimEnd()); if (said.Count > 300) said.RemoveAt(0); }
            shell.Window.Dispatcher.BeginInvoke(new Action(delegate { if (mine == run) Understand(line); }));
        }

        static void Understand(string line)
        {
            Match ready = Regex.Match(line, "TWISTCLIP_READY .*\"port\": ?([0-9]+)");
            if (ready.Success) { address = "http://localhost:" + ready.Groups[1].Value + "/"; Running(); return; }
            Match other = Regex.Match(line, "already running at (http://localhost:[0-9]+/)");
            if (other.Success) { address = other.Groups[1].Value; return; }
            if (address.Length > 0) return;
            if (line.Contains("UPGRADING TWISTCLIP") || line.Contains("Downloading update")) { shell.Head("Getting the new version"); shell.Detail("Your projects and settings stay as they are."); }
            else if (line.Contains("Installing Python packages")) shell.Detail("Adding what the new version needs. This can take a minute.");
            else if (line.Contains("Starting server")) { shell.Head("Opening TwistClip"); shell.Detail("Almost there."); }
        }

        static void Running()
        {
            shell.Progress(1, true);
            shell.Say("TwistClip is open", "It is in your browser. Keep this window while you use it. You can minimise it.", "Open in browser", "Quit", address);
            shell.OnMain = Browse;
            shell.OnQuiet = delegate { shell.Window.Close(); };
        }

        static void Browse() { try { Process.Start(address); } catch { } }

        /// <summary>The person opened TwistClip again while it is already open.</summary>
        static void Again()
        {
            if (address.Length > 0) { Browse(); return; }
            shell.Window.WindowState = WindowState.Normal;
            shell.Window.Activate();
        }

        // ---- stopping ------------------------------------------------------ //

        static bool MayClose()
        {
            if (leaving || address.Length == 0) return true;
            shell.Window.WindowState = WindowState.Normal;
            shell.Say("Quit TwistClip?", "Anything it is still making will stop. Your projects are saved.", "Quit", "Keep it open", null);
            shell.OnMain = Leave;
            shell.OnQuiet = Running;
            return false;
        }

        static void Leave() { leaving = true; shell.Window.Close(); }

        static void Stop()
        {
            run++;
            if (job != IntPtr.Zero) { TerminateJobObject(job, 0); CloseHandle(job); job = IntPtr.Zero; }
            try { if (engine != null) engine.WaitForExit(4000); } catch { }
        }

        static void Ended()
        {
            bool elsewhere = false;
            lock (said) foreach (string s in said) if (s.Contains("already running at")) elsewhere = true;
            if (elsewhere) { Leave(); return; } // another copy of TwistClip is open, and the browser shows it now
            Failed(address.Length > 0 ? "TwistClip stopped by itself. Your projects are saved." : Reason());
        }

        static string Reason()
        {
            lock (said)
                for (int i = said.Count - 1; i >= 0; i--)
                {
                    Match m = Regex.Match(said[i], @"^\s*\[?XX\]?\s+(.+)$");
                    if (m.Success) return m.Groups[1].Value.Replace(" See the messages above.", "").Replace("run the launcher again", "try again");
                }
            return "Something stopped it while it was starting.";
        }

        static void Failed(string why)
        {
            address = "";
            Stop();
            shell.Progress(0, false);
            shell.Say("TwistClip did not open", why, "Try again", "Copy the details", "The details help when you ask for support.");
            shell.OnMain = Begin;
            shell.OnQuiet = delegate { try { lock (said) Clipboard.SetText(string.Join(Environment.NewLine, said.ToArray())); shell.Say("TwistClip did not open", why, "Try again", "Copied", "The details help when you ask for support."); } catch { } };
        }

        // Everything TwistClip starts belongs to one group, so nothing is left running after it closes.
        static IntPtr Together()
        {
            IntPtr j = CreateJobObject(IntPtr.Zero, null);
            ExtendedLimits limits = new ExtendedLimits();
            limits.Basic.Flags = 0x2000; // ends with this program, even if it crashes
            int size = Marshal.SizeOf(typeof(ExtendedLimits));
            IntPtr p = Marshal.AllocHGlobal(size);
            try { Marshal.StructureToPtr(limits, p, false); SetInformationJobObject(j, 9, p, (uint)size); }
            finally { Marshal.FreeHGlobal(p); }
            return j;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct BasicLimits { public long A, B; public uint Flags; public UIntPtr C, D; public uint E; public UIntPtr F; public uint G, H; }
        [StructLayout(LayoutKind.Sequential)]
        struct ExtendedLimits { public BasicLimits Basic; public ulong I1, I2, I3, I4, I5, I6; public UIntPtr M1, M2, M3, M4; }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObject(IntPtr security, string name);
        [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job, int kind, IntPtr info, uint size);
        [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
        [DllImport("kernel32.dll")] static extern bool TerminateJobObject(IntPtr job, uint code);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    }

    /// <summary>Uninstalling. It runs from a copy in the temp folder, because a program cannot delete itself.</summary>
    static class Remover
    {
        public static string Me { get { return Process.GetCurrentProcess().MainModule.FileName; } }

        public static int Main(string dir, string home, bool quiet)
        {
            if (dir.Length == 0)
            {
                if (!File.Exists(Path.Combine(home, Copy.Marker)))
                {
                    if (!quiet) MessageBox.Show("TwistClip is not installed in this folder:\n" + home, "TwistClip");
                    return 1;
                }
                string copy = Path.Combine(Path.GetTempPath(), "TwistClip-uninstall.exe");
                try { File.Copy(Me, copy, true); }
                catch { copy = Path.Combine(Path.GetTempPath(), "TwistClip-uninstall-" + Guid.NewGuid().ToString("N").Substring(0, 6) + ".exe"); File.Copy(Me, copy, true); }
                Process p = Process.Start(new ProcessStartInfo(copy, "/remove \"" + home + "\"" + (quiet ? " /quiet" : "")) { UseShellExecute = false, WorkingDirectory = Path.GetTempPath() });
                return 0;
            }
            if (quiet) { try { Thread.Sleep(500); Copy.Remove(dir); return 0; } catch { return 1; } }

            string data = Environment.GetEnvironmentVariable("TWISTCLIP_DATA");
            if (string.IsNullOrEmpty(data)) data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TWISTCLIP");
            Application app = new Application();
            Shell shell = new Shell("Remove TwistClip");
            Action ask = null;
            bool working = false;
            shell.MayClose = delegate { return !working; };
            ask = delegate
            {
                shell.Progress(1, false);
                shell.Say("Remove TwistClip?", "The app goes. Your projects, clips and settings stay on this computer.", "Remove", "Keep it", "Your projects are in " + data);
                shell.OnQuiet = delegate { shell.Window.Close(); };
                shell.OnMain = delegate
                {
                    working = true;
                    shell.Say("Removing", "This takes a moment.", null, null, null);
                    shell.Creep(0, 4);
                    Thread t = new Thread(delegate()
                    {
                        string failed = null;
                        try { Copy.Remove(dir); } catch (Exception e) { failed = e.Message; }
                        shell.Window.Dispatcher.BeginInvoke(new Action(delegate
                        {
                            working = false;
                            if (failed != null) { shell.Say("It was not removed", failed, "Try again", "Close", null); shell.OnMain = ask; return; }
                            shell.Progress(0, false);
                            shell.Say("TwistClip is removed", "Your projects are still here if you come back.", "Close", "Open my projects folder", data);
                            shell.OnMain = delegate { shell.Window.Close(); };
                            shell.OnQuiet = delegate { try { if (Directory.Exists(data)) Process.Start("explorer.exe", "\"" + data + "\""); } catch { } };
                        }));
                    });
                    t.IsBackground = true;
                    t.Start();
                };
            };
            ask();
            app.Run(shell.Window);
            return 0;
        }
    }
}
