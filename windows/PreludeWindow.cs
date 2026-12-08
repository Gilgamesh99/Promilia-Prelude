using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class PreludeWindow : Form
{
    private const string Brand = "星原序曲 · Promilia Prelude";
    private static readonly Color DarkPaper = Color.FromArgb(32, 33, 31);
    private static readonly Color LightPaper = Color.FromArgb(246, 243, 237);
    private bool lightTheme;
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
        Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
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
        ApplyAppearance(lightTheme);
        browser.Dock = DockStyle.Fill;
        Controls.Add(browser);
        Shown += Initialize;
    }

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);

    protected override void OnHandleCreated(EventArgs args)
    {
        base.OnHandleCreated(args);
        ApplyAppearance(lightTheme);
    }

    private void ApplyAppearance(bool light)
    {
        lightTheme = light;
        bool highContrast = SystemInformation.HighContrast;
        BackColor = highContrast ? SystemColors.Window : (light ? LightPaper : DarkPaper);
        browser.DefaultBackgroundColor = BackColor;
        if (!IsHandleCreated) return;
        int darkCaption = light || highContrast ? 0 : 1;
        int captionColor = highContrast ? -1 : ColorTranslator.ToWin32(BackColor);
        DwmSetWindowAttribute(Handle, 20, ref darkCaption, sizeof(int));
        DwmSetWindowAttribute(Handle, 35, ref captionColor, sizeof(int));
    }

    protected override void OnSystemColorsChanged(EventArgs args)
    {
        base.OnSystemColorsChanged(args);
        if (browser != null) ApplyAppearance(lightTheme);
    }

    private static bool StartsLight(string mode)
    {
        if (mode != "system") return mode == "light";
        object value = Microsoft.Win32.Registry.GetValue(
            @"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme", 1);
        return !Object.Equals(value, 0);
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
            core.WebMessageReceived += (s, e) => {
                if (!IsLocalPage(e.Source)) return;
                string message = e.WebMessageAsJson;
                if (message == "\"appearance:light\"") ApplyAppearance(true);
                else if (message == "\"appearance:dark\"") ApplyAppearance(false);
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
                    return;
                }
                e.Cancel = true;
                if (!loaded) Fail();
                else if (e.IsUserInitiated && !e.IsRedirected) OpenExternal(e.Uri);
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

    [STAThread]
    private static int Main(string[] args)
    {
        Uri local;
        if ((args.Length != 2 && args.Length != 3) || !Uri.TryCreate(args[0], UriKind.Absolute, out local) ||
            local.Scheme != Uri.UriSchemeHttp || local.Host != "127.0.0.1" || local.UserInfo.Length != 0 ||
            String.IsNullOrWhiteSpace(args[1])) return 2;
        try
        {
            string userData = Directory.CreateDirectory(Path.GetFullPath(args[1])).FullName;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new PreludeWindow(local, userData, StartsLight(args.Length == 3 ? args[2] : "dark")))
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
