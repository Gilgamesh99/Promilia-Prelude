using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: System.Reflection.AssemblyTitle("星原序曲 · 桌面窗口")]
[assembly: System.Reflection.AssemblyDescription("使用 WebView2 显示星原序曲桌面界面。")]

internal sealed class PreludeWindow : Form
{
    private const string Brand = "星原序曲 · Promilia Prelude";
    private static readonly Color DarkPaper = Color.FromArgb(0x28, 0x30, 0x3d);
    private static readonly Color LightPaper = Color.FromArgb(0xf1, 0xf3, 0xf6);
    private static readonly Color DarkGlaze = Color.FromArgb(0x20, 0x21, 0x2a);
    private static readonly Color LightGlaze = Color.FromArgb(0xf7, 0xf4, 0xf0);
    private static readonly Regex AppearanceMessage = new Regex(
        @"\A""appearance:(light|dark):(none|[0-9a-f]{6})""\z", RegexOptions.CultureInvariant);
    private const int WmSettingChange = 0x001a, WmThemeChanged = 0x031a;
    private const int WmReopen = 0x8001; // WM_APP + 1, native.focus_window
    private const int WmGetIcon = 0x007f, WmSetIcon = 0x0080, WmNcDestroy = 0x0082, WmDpiChanged = 0x02e0;
    private const int IconSmall = 0, IconBig = 1, IconSmall2 = 2;
    private const int ImageIcon = 1, SmCxIcon = 11, SmCyIcon = 12, SmCxSmIcon = 49, SmCySmIcon = 50;
    // The Framework compiler's /win32icon group and the stock IDI_APPLICATION both use 32512.
    private static readonly IntPtr ApplicationIconId = new IntPtr(32512);
    private static readonly IntPtr HostModule = GetModuleHandle(null);
    private readonly Dictionary<Size, IntPtr> windowIcons = new Dictionary<Size, IntPtr>();
    private int windowDpi = 96;
    private bool lightTheme;
    private Color sceneColor = Color.Empty;
    private bool windowsSolid;
    private bool acceptsAppearance;
    private bool? sentWindowsSolid;
    private int? appliedCaption;
    private int appliedDark;
    private readonly Uri address;
    private readonly string profile;
    private readonly WebView2 browser = new WebView2();
    private bool loaded;
    private bool closing;
    private int exitCode;

    private PreludeWindow(Uri address, string profile, bool lightTheme)
    {
        this.address = address;
        this.profile = profile;
        this.lightTheme = lightTheme;
        Text = Brand;
        StartPosition = FormStartPosition.Manual;
        Rectangle work = Screen.FromPoint(Cursor.Position).WorkingArea;
        Location = work.Location;
        using (Graphics display = CreateGraphics())
        {
            float scale = display.DpiX / 96f;
            MinimumSize = FitToScreen(420, 340, scale, work);
            Size = FitToScreen(1280, 850, scale, work);
        }
        Location = new Point(work.Left + (work.Width - Width) / 2, work.Top + (work.Height - Height) / 2);
        RefreshSystemAppearance();
        browser.Dock = DockStyle.Fill;
        Controls.Add(browser);
        Shown += Initialize;
    }

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true, EntryPoint = "GetModuleHandleW")]
    private static extern IntPtr GetModuleHandle(string moduleName);

    [DllImport("user32.dll", ExactSpelling = true, EntryPoint = "LoadImageW")]
    private static extern IntPtr LoadImage(IntPtr module, IntPtr name, int type, int width, int height, int flags);

    [DllImport("user32.dll")]
    private static extern IntPtr CopyImage(IntPtr image, int type, int width, int height, int flags);

    [DllImport("user32.dll")]
    private static extern bool DestroyIcon(IntPtr icon);

    [DllImport("user32.dll", ExactSpelling = true, EntryPoint = "SendMessageW")]
    private static extern IntPtr SendMessage(IntPtr hwnd, int message, IntPtr wParam, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern int GetDpiForWindow(IntPtr hwnd);

    [DllImport("user32.dll")]
    private static extern int GetSystemMetricsForDpi(int index, int dpi);

    [DllImport("user32.dll")]
    private static extern IntPtr MonitorFromWindow(IntPtr hwnd, int flags);

    [DllImport("shcore.dll")]
    private static extern int GetDpiForMonitor(IntPtr monitor, int type, out int dpiX, out int dpiY);

    private const int WmSize = 0x0005, WmNcCalcSize = 0x0083, WmSysCommand = 0x0112;
    private const int ScClose = 0xf060, ScMinimize = 0xf020, ScMaximize = 0xf030, ScRestore = 0xf120;
    private bool regionsAvailable, frameRequested, immersive, lastMaximized, restoreImmersive;

    [DllImport("user32.dll")]
    private static extern bool SetWindowPos(IntPtr hwnd, IntPtr after, int x, int y, int cx, int cy, int flags);

    [DllImport("user32.dll")]
    private static extern bool IsZoomed(IntPtr hwnd);

    private bool IsDesktopDocument(string url)
    {
        // All pages are fragments of the same trusted launcher document.
        return address.PathAndQuery == "/?window=desktop" && address.Fragment.Length == 0 &&
               (url == address.AbsoluteUri || (url != null && url.StartsWith(address.AbsoluteUri + "#", StringComparison.Ordinal)));
    }

    private void SendFrameState()
    {
        if (!acceptsAppearance || closing || !IsHandleCreated || !IsLocalPage(browser.CoreWebView2.Source)) return;
        lastMaximized = IsZoomed(Handle);
        browser.CoreWebView2.PostWebMessageAsString(!immersive ? "frame:normal" :
            lastMaximized ? "frame:maximized" : "frame:active");
    }

    private void SetImmersive(bool requested)
    {
        frameRequested = requested;
        bool active = requested && regionsAvailable && !SystemInformation.HighContrast;
        if (immersive == active || !IsHandleCreated || closing) return;
        immersive = active;
        // Preserve WS_CAPTION and WS_THICKFRAME, including native snap, shadow and resize handling.
        if (!SetWindowPos(Handle, IntPtr.Zero, 0, 0, 0, 0, 0x37)) immersive = false; // SWP_FRAMECHANGED
        SendFrameState();
    }

    private void HandleFrameMessage(string json)
    {
        if (immersive)
        {
            // Only fixed system commands. Never interpret an argument as a native message.
            int command;
            if (json == "\"frame:close\"") command = ScClose;
            else if (json == "\"frame:minimize\"") command = ScMinimize;
            else if (json == "\"frame:toggle\"") command = IsZoomed(Handle) ? ScRestore : ScMaximize;
            else return;
            BeginInvoke((MethodInvoker)delegate {
                if (immersive && !closing && IsHandleCreated && IsDesktopDocument(browser.CoreWebView2.Source))
                    SendMessage(Handle, WmSysCommand, new IntPtr(command), IntPtr.Zero);
            });
        }
    }

    protected override void SetBoundsCore(int x, int y, int width, int height, BoundsSpecified specified)
    {
        // WinForms restores its cached client height using a full title bar. Keep the native outer size.
        if (restoreImmersive && WindowState == FormWindowState.Normal && specified == BoundsSpecified.All &&
            width == RestoreBounds.Width && height > RestoreBounds.Height) height = RestoreBounds.Height;
        if (WindowState == FormWindowState.Normal) restoreImmersive = false;
        base.SetBoundsCore(x, y, width, height, specified);
    }

    private static int CurrentDpi(IntPtr hwnd)
    {
        try
        {
            int dpi = GetDpiForWindow(hwnd);
            if (dpi > 0) return dpi;
        }
        catch (EntryPointNotFoundException) // Windows 10 before version 1607.
        {
            int dpiX, dpiY;
            if (GetDpiForMonitor(MonitorFromWindow(hwnd, 2), 0, out dpiX, out dpiY) == 0) return dpiX;
        }
        using (var display = Graphics.FromHwnd(hwnd)) return (int)Math.Round(display.DpiX);
    }

    private static Size IconSizeForDpi(bool small, int dpi)
    {
        int width, height;
        try
        {
            width = GetSystemMetricsForDpi(small ? SmCxSmIcon : SmCxIcon, dpi);
            height = GetSystemMetricsForDpi(small ? SmCySmIcon : SmCyIcon, dpi);
        }
        catch (EntryPointNotFoundException)
        {
            width = height = (dpi * (small ? 16 : 32) + 48) / 96;
        }
        // 256 is the largest ICO frame. Bound the sizes cached for arbitrary WM_GETICON requests.
        return new Size(Math.Max(1, Math.Min(width, 256)), Math.Max(1, Math.Min(height, 256)));
    }

    private IntPtr WindowIcon(bool small, int dpi)
    {
        Size size = IconSizeForDpi(small, dpi);
        IntPtr icon;
        if (windowIcons.TryGetValue(size, out icon)) return icon;
        // No LR_SHARED: each distinct handle belongs to this window until WM_NCDESTROY.
        icon = LoadImage(HostModule, ApplicationIconId, ImageIcon, size.Width, size.Height, 0);
        if (icon == IntPtr.Zero)
        {
            const int LrCopyFromResource = 0x4000;
            icon = CopyImage(SystemIcons.Application.Handle, ImageIcon, size.Width, size.Height, LrCopyFromResource);
        }
        if (icon != IntPtr.Zero) windowIcons.Add(size, icon);
        return icon;
    }

    private void SetWindowIcons(IntPtr hwnd)
    {
        SendMessage(hwnd, WmSetIcon, new IntPtr(IconSmall), WindowIcon(true, windowDpi));
        SendMessage(hwnd, WmSetIcon, new IntPtr(IconBig), WindowIcon(false, windowDpi));
    }

    protected override void CreateHandle()
    {
        // Form.CreateHandle installs its default icons after raising HandleCreated.
        base.CreateHandle();
        windowDpi = CurrentDpi(Handle);
        SetWindowIcons(Handle);
        appliedCaption = null;
        ApplyAppearance();
    }

    protected override void WndProc(ref Message message)
    {
        if (message.Msg == WmSize && message.WParam != IntPtr.Zero && immersive) restoreImmersive = true;
        if (immersive && message.Msg == WmNcCalcSize && message.WParam != IntPtr.Zero) // WM_NCCALCSIZE
        {
            int left = Marshal.ReadInt32(message.LParam), top = Marshal.ReadInt32(message.LParam, 4);
            base.WndProc(ref message);
            // Keep Windows’ side and bottom borders. Maximized windows extend beyond the work area.
            int inset = IsZoomed(message.HWnd) ? Marshal.ReadInt32(message.LParam) - left : (4 * windowDpi + 48) / 96;
            Marshal.WriteInt32(message.LParam, 4, top + inset);
            message.Result = IntPtr.Zero;
            return;
        }
        if (immersive && message.Msg == WmSize && message.WParam.ToInt32() != 1 &&
            lastMaximized != IsZoomed(message.HWnd)) SendFrameState(); // WM_SIZE except SIZE_MINIMIZED
        if (message.Msg == WmReopen)
        {
            if (loaded && !closing && acceptsAppearance && IsLocalPage(browser.CoreWebView2.Source))
                browser.CoreWebView2.PostWebMessageAsString("window:reopen");
            return;
        }
        if (message.Msg == WmGetIcon)
        {
            long kind = message.WParam.ToInt64();
            if (kind == IconSmall || kind == IconBig || kind == IconSmall2)
            {
                long requested = message.LParam.ToInt64();
                int dpi = requested > 0 && requested <= UInt16.MaxValue ? (int)requested : windowDpi;
                message.Result = WindowIcon(kind != IconBig, dpi);
                if (message.Result != IntPtr.Zero) return;
            }
        }
        else if (message.Msg == WmDpiChanged)
        {
            int dpi = (int)(message.WParam.ToInt64() & 0xffff);
            if (dpi > 0) windowDpi = dpi;
            base.WndProc(ref message);
            SetWindowIcons(message.HWnd);
            return;
        }

        base.WndProc(ref message);
        if (message.Msg == WmSettingChange || message.Msg == WmThemeChanged)
            RefreshSystemAppearance();
        else if (message.Msg == WmNcDestroy)
        {
            // USER32 and the shell borrow these handles. Release them after the HWND is detached.
            foreach (IntPtr icon in windowIcons.Values) DestroyIcon(icon);
            windowIcons.Clear();
        }
    }

    private static int GlazeChannel(int art, int glaze, int percent)
    {
        return (art * (100 - percent) + glaze * percent + 50) / 100;
    }

    private Color CaptionSurface()
    {
        if (windowsSolid || sceneColor.IsEmpty) return lightTheme ? LightPaper : DarkPaper;
        // Match the frosted upper rail. Even a black/white source leaves 6.1:1 / 5:1 text contrast.
        Color glaze = lightTheme ? LightGlaze : DarkGlaze;
        int percent = lightTheme ? 57 : 65;
        return Color.FromArgb(GlazeChannel(sceneColor.R, glaze.R, percent),
                              GlazeChannel(sceneColor.G, glaze.G, percent),
                              GlazeChannel(sceneColor.B, glaze.B, percent));
    }

    private void ApplyAppearance()
    {
        bool highContrast = SystemInformation.HighContrast;
        Color paper = highContrast ? SystemColors.Window : (lightTheme ? LightPaper : DarkPaper);
        if (BackColor != paper) BackColor = paper;
        if (browser.DefaultBackgroundColor != paper) browser.DefaultBackgroundColor = paper;
        if (!IsHandleCreated) return;
        int darkCaption = lightTheme || highContrast ? 0 : 1;
        int captionColor = highContrast ? -1 : ColorTranslator.ToWin32(CaptionSurface());
        if (appliedDark == darkCaption && appliedCaption == captionColor) return;
        appliedDark = darkCaption;
        appliedCaption = captionColor;
        int textColor = highContrast ? -1 : ColorTranslator.ToWin32(lightTheme ? Color.Black : Color.White);
        if (DwmSetWindowAttribute(Handle, 20, ref darkCaption, sizeof(int)) != 0)
            DwmSetWindowAttribute(Handle, 19, ref darkCaption, sizeof(int)); // Earlier Windows 10 dark captions.
        // Windows 10 leaves unsupported color attributes with the system renderer.
        DwmSetWindowAttribute(Handle, 35, ref captionColor, sizeof(int));
        DwmSetWindowAttribute(Handle, 36, ref textColor, sizeof(int));
    }

    private static bool PersonalizationEnabled(string name)
    {
        try
        {
            object value = Microsoft.Win32.Registry.GetValue(
                @"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", name, 1);
            return !Object.Equals(value, 0);
        }
        catch (System.Security.SecurityException) { }
        catch (UnauthorizedAccessException) { }
        catch (IOException) { }
        return true;
    }

    private void SendSystemMaterial(CoreWebView2 core)
    {
        if (!acceptsAppearance || sentWindowsSolid == windowsSolid || !IsLocalPage(core.Source)) return;
        core.PostWebMessageAsString(windowsSolid ? "system-material:solid" : "system-material:glass");
        sentWindowsSolid = windowsSolid;
    }

    private void RefreshSystemAppearance()
    {
        if (browser == null || closing || IsDisposed) return;
        if (frameRequested) SetImmersive(true);
        windowsSolid = SystemInformation.HighContrast || !PersonalizationEnabled("EnableTransparency");
        ApplyAppearance();
        if (sentWindowsSolid.HasValue) SendSystemMaterial(browser.CoreWebView2);
    }

    protected override void OnActivated(EventArgs args)
    {
        base.OnActivated(args);
        RefreshSystemAppearance();
    }

    protected override void OnSystemColorsChanged(EventArgs args)
    {
        base.OnSystemColorsChanged(args);
        RefreshSystemAppearance();
    }

    private static bool StartsLight(string mode)
    {
        return mode == "system" ? PersonalizationEnabled("AppsUseLightTheme") : mode == "light";
    }

    private static Size FitToScreen(int width, int height, float scale, Rectangle work)
    {
        return new Size(Math.Min(work.Width, (int)Math.Round(width * scale)),
                        Math.Min(work.Height, (int)Math.Round(height * scale)));
    }

    protected override void OnFormClosing(FormClosingEventArgs args)
    {
        base.OnFormClosing(args);
        if (!args.Cancel) closing = true;
    }

    private void Fail()
    {
        if (closing || IsDisposed || exitCode != 0) return;
        exitCode = 2;
        BeginInvoke((MethodInvoker)Close);
    }

    private bool IsLocalPage(string value)
    {
        Uri target;
        return Uri.TryCreate(value, UriKind.Absolute, out target) && target.Scheme == address.Scheme &&
               target.Host == address.Host && target.Port == address.Port && target.UserInfo.Length == 0;
    }

    private void OpenExternal(string value)
    {
        Uri target;
        if (String.IsNullOrWhiteSpace(value) || value.Length > 4096 ||
            !Uri.TryCreate(value, UriKind.Absolute, out target) || target.Scheme != Uri.UriSchemeHttps ||
            String.IsNullOrEmpty(target.Host) || target.UserInfo.Length != 0 || target.IsLoopback) return;
        try
        {
            Process opened = Process.Start(new ProcessStartInfo(target.AbsoluteUri) { UseShellExecute = true });
            if (opened != null) opened.Dispose();
        }
        catch (System.ComponentModel.Win32Exception)
        {
            MessageBox.Show(this, "无法打开此链接，请检查系统的默认浏览器设置。", Brand,
                            MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    private async void Initialize(object sender, EventArgs args)
    {
        try
        {
            var environment = await CoreWebView2Environment.CreateAsync(null, profile, null);
            if (closing) return;
            await browser.EnsureCoreWebView2Async(environment);
            if (closing) return;
            var core = browser.CoreWebView2;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.IsWebMessageEnabled = true;
            core.Settings.AreHostObjectsAllowed = false;
            try
            {
                core.Settings.IsNonClientRegionSupportEnabled = true;
                regionsAvailable = core.Settings.IsNonClientRegionSupportEnabled;
            }
            catch (NotImplementedException) { }
            catch (COMException) { }
            // This event belongs to the top-level WebView. Ignore messages from superseded documents.
            core.WebMessageReceived += (s, e) => {
                Uri current;
                if (closing || !acceptsAppearance || !IsLocalPage(e.Source) ||
                    !Uri.TryCreate(core.Source, UriKind.Absolute, out current) || !current.Equals(new Uri(e.Source))) return;
                string json = e.WebMessageAsJson;
                if (json.Length > 25) return;
                if (json.StartsWith("\"frame:", StringComparison.Ordinal))
                {
                    if (!IsDesktopDocument(e.Source) || !IsDesktopDocument(core.Source)) return;
                    if (json == "\"frame:ready\"") SetImmersive(true);
                    else HandleFrameMessage(json);
                    return;
                }
                Match match = AppearanceMessage.Match(json);
                if (!match.Success) return;
                lightTheme = match.Groups[1].Value == "light";
                string color = match.Groups[2].Value;
                sceneColor = color == "none" ? Color.Empty : Color.FromArgb(unchecked((int)0xff000000) |
                    Int32.Parse(color, NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture));
                ApplyAppearance();
                SendSystemMaterial(core);
            };

            // Apply the origin check to document loads; the news feed may still use HTTPS images.
            core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.Document);
            core.WebResourceRequested += (s, e) => {
                if (!IsLocalPage(e.Request.Uri))
                    e.Response = environment.CreateWebResourceResponse(null, 403, "Forbidden", "Content-Length: 0");
            };
            ulong currentNavigation = 0;
            core.NavigationStarting += (s, e) => {
                if (IsLocalPage(e.Uri))
                {
                    currentNavigation = e.NavigationId;
                    acceptsAppearance = false;
                    SetImmersive(false);
                    sentWindowsSolid = null;
                    return;
                }
                e.Cancel = true;
                if (!loaded) Fail();
                else if (e.IsUserInitiated && !e.IsRedirected) OpenExternal(e.Uri);
            };
            core.ContentLoading += (s, e) => {
                if (e.NavigationId != currentNavigation) return;
                acceptsAppearance = !e.IsErrorPage && IsLocalPage(core.Source);
                sceneColor = Color.Empty;
                ApplyAppearance();
            };
            core.FrameNavigationStarting += (s, e) => { if (!IsLocalPage(e.Uri)) e.Cancel = true; };
            core.NewWindowRequested += (s, e) => {
                e.Handled = true;
                if (!e.IsUserInitiated) return;
                if (IsLocalPage(e.Uri)) core.Navigate(e.Uri);
                else OpenExternal(e.Uri);
            };
            core.LaunchingExternalUriScheme += (s, e) => e.Cancel = true;
            core.NavigationCompleted += (s, e) => {
                // A reload can finish the replaced document with ConnectionAborted after the new one starts.
                if (closing || e.NavigationId != currentNavigation ||
                    e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;
                if (!e.IsSuccess || e.HttpStatusCode >= 400) { Fail(); return; }
                loaded = true;
            };
            core.DocumentTitleChanged += (s, e) => {
                string title = core.DocumentTitle;
                if (IsLocalPage(core.Source) && !String.IsNullOrWhiteSpace(title)) Text = title;
            };
            core.ProcessFailed += (s, e) => {
                if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited ||
                    e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited) Fail();
            };
            core.WindowCloseRequested += (s, e) => Close();
            core.Navigate(address.AbsoluteUri);
        }
        catch (Exception)
        {
            Fail();
        }
    }

    // In this short-lived helper, wait for Windows to accept the folder request.
    // The parent enforces a timeout without blocking the WebView UI thread.
    private static T AwaitShell<T>(Windows.Foundation.IAsyncOperation<T> operation)
    {
        using (var completed = new System.Threading.ManualResetEvent(false))
        {
            operation.Completed = (sender, status) => completed.Set();
            completed.WaitOne();
            return operation.GetResults();
        }
    }

    private static int ShowInExplorer(string path, bool selectFile)
    {
        try
        {
            if (!Path.IsPathRooted(path)) return 2;
            path = Path.GetFullPath(path);
            if (selectFile)
            {
                if (!File.Exists(path)) return 2;
                string folder = Path.GetDirectoryName(path);
                // Some Windows profiles permit opening a folder but not acquiring a StorageFile.
                try
                {
                    var options = new Windows.System.FolderLauncherOptions();
                    options.ItemsToSelect.Add(AwaitShell(Windows.Storage.StorageFile.GetFileFromPathAsync(path)));
                    if (AwaitShell(Windows.System.Launcher.LaunchFolderPathAsync(folder, options))) return 0;
                }
                catch (UnauthorizedAccessException) { }
                catch (COMException) { }
                path = folder;
            }
            if (!Directory.Exists(path) || !AwaitShell(Windows.System.Launcher.LaunchFolderPathAsync(path))) return 2;
            return selectFile ? 3 : 0; // Folder opened without selecting the image.
        }
        catch (Exception) { return 2; }
    }

    private static int PickPath(string[] args)
    {
        try
        {
            Application.EnableVisualStyles();
            string selected;
            if (args[0] == "--folder")
            {
                using (var dialog = new FolderBrowserDialog { Description = args[1], SelectedPath = args[2] })
                {
                    if (dialog.ShowDialog() != DialogResult.OK) return 0;
                    selected = dialog.SelectedPath;
                }
            }
            else
            {
                string ext = Path.GetExtension(args[2]).TrimStart('.');
                using (var dialog = new SaveFileDialog { Title = args[1], FileName = Path.GetFileName(args[2]),
                       DefaultExt = ext, RestoreDirectory = true, Filter = ext.ToUpperInvariant() + "|*." + ext })
                {
                    if (dialog.ShowDialog() != DialogResult.OK) return 0;
                    selected = dialog.FileName;
                }
            }
            byte[] bytes = System.Text.Encoding.UTF8.GetBytes(selected);
            using (var output = Console.OpenStandardOutput()) output.Write(bytes, 0, bytes.Length);
            return 0;
        }
        catch (Exception) { return 2; }
    }

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length == 2 && (args[0] == "--open-folder" || args[0] == "--select-file"))
            return ShowInExplorer(args[1], args[0] == "--select-file");
        if (args.Length == 3 && (args[0] == "--folder" || args[0] == "--save")) return PickPath(args);
        Uri local;
        if ((args.Length != 2 && args.Length != 3) || !Uri.TryCreate(args[0], UriKind.Absolute, out local) ||
            local.Scheme != Uri.UriSchemeHttp || local.Host != "127.0.0.1" || local.UserInfo.Length != 0 ||
            String.IsNullOrWhiteSpace(args[1])) return 2;
        try
        {
            string userData = Directory.CreateDirectory(Path.GetFullPath(args[1])).FullName;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new PreludeWindow(local, userData, StartsLight(args.Length == 3 ? args[2] : "light")))
            {
                Application.Run(window);
                return window.exitCode;
            }
        }
        catch (Exception)
        {
            return 2;
        }
    }
}
