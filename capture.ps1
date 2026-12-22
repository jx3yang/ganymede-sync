# Windows PowerShell 5.1. Emit one UTF-8 JSON record per foreground Dofus view.
[CmdletBinding()]
param(
    [ValidateRange(250,60000)][int]$IntervalMs = 1250,
    [string]$Character = '',
    [switch]$Once
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -ReferencedAssemblies System.Drawing,System -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;

public sealed class DofusView {
    [StructLayout(LayoutKind.Sequential)]
    struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr hwnd, out Rect r);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr hwnd, ref Point point);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out int pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern int GetWindowText(IntPtr hwnd, StringBuilder title, int size);
    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr ctx);

    public int Width, Height, ScanWidth, ScanHeight;
    public string Title;
    public byte[] Pixels;
    IntPtr window;
    Point origin;

    static string ReadTitle(IntPtr hwnd) {
        var text = new StringBuilder(512);
        GetWindowText(hwnd, text, text.Capacity);
        return text.ToString();
    }
    public bool Current() {
        Rect r;
        Point point = Point.Empty;
        return window == GetForegroundWindow() && IsWindowVisible(window) && !IsIconic(window)
            && ReadTitle(window) == Title && ClientToScreen(window, ref point) && point == origin
            && GetClientRect(window, out r) && Width == r.Right && Height == r.Bottom;
    }
    public static DofusView Capture(string character, int limit) {
        IntPtr hwnd = GetForegroundWindow();
        int pid;
        Rect r;
        Point pt = Point.Empty;
        if (hwnd == IntPtr.Zero || GetWindowThreadProcessId(hwnd, out pid) == 0 ||
            !GetClientRect(hwnd, out r) || !ClientToScreen(hwnd, ref pt) ||
            r.Right < 320 || r.Bottom < 240) return null;
        try {
            using (var proc = System.Diagnostics.Process.GetProcessById(pid))
                if (!proc.ProcessName.Equals("Dofus", StringComparison.OrdinalIgnoreCase)) return null;
        } catch (ArgumentException) { return null; } // exited between foreground and PID lookup
        string title = ReadTitle(hwnd);
        var match = Regex.Match(title, @"^(.+?) - .+? - \d+(?:\.\d+)+ - Release$", RegexOptions.IgnoreCase);
        if (!match.Success || (character.Length != 0 &&
            !match.Groups[1].Value.Equals(character, StringComparison.OrdinalIgnoreCase))) return null;

        var v = new DofusView { window=hwnd, origin=pt, Title=title, Width=r.Right, Height=r.Bottom };
        // Enlarge small text before thresholding while capping the OCR image size.
        double scale = Math.Min(v.Width <= 1920 && v.Height <= 1200 ? 2.0 : 1.0,
                                (double)limit / Math.Max(v.Width, v.Height));
        v.ScanWidth = (int)(v.Width * scale);
        v.ScanHeight = (int)(v.Height * scale);
        if (!v.Current()) return null;
        using (var raw = new Bitmap(v.Width, v.Height, PixelFormat.Format32bppRgb)) {
            using (var g = Graphics.FromImage(raw))
                g.CopyFromScreen(pt, Point.Empty, raw.Size, CopyPixelOperation.SourceCopy);
            if (!v.Current()) return null;
            if (scale == 1.0) v.Read(raw);
            else using (var scaled = new Bitmap(raw, v.ScanWidth, v.ScanHeight)) v.Read(scaled);
        }
        return v;
    }
    void Read(Bitmap bitmap) {
        var data = bitmap.LockBits(new Rectangle(0, 0, ScanWidth, ScanHeight),
                                   ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
        try {
            Pixels = new byte[ScanWidth * ScanHeight * 4];
            Marshal.Copy(data.Scan0, Pixels, 0, Pixels.Length);
        } finally { bitmap.UnlockBits(data); }
    }
    public byte[] ForOcr() {
        // Dofus text is light on dark panels. Preserve the color buffer separately.
        byte[] gray = new byte[ScanWidth * ScanHeight];
        for (int i=0; i<gray.Length; i++) {
            int p = 4*i;
            int luminance = 30*Pixels[p+2] + 59*Pixels[p+1] + 11*Pixels[p];
            gray[i] = luminance > 15000 ? (byte)0 : (byte)255;
        }
        return gray;
    }
    // Look for highlighted text inside its box or a green tick just left of it.
    public bool HasColor(int x, int y, int w, int h, bool tick) {
        int left = tick ? x - (int)(2.6*h) : x;
        int right = tick ? x - (int)(0.3*h) : x + w;
        int count = 0;
        for (int j=Math.Max(0,y); j<Math.Min(ScanHeight,y+h); ++j) {
            for (int i=Math.Max(0,left); i<Math.Min(ScanWidth,right); ++i) {
                int offset = (j*ScanWidth+i)*4;
                int b=Pixels[offset], g=Pixels[offset+1], r=Pixels[offset+2];
                bool hit = tick ? (g>140 && g-r>38 && g-b>60) :
                                  (r>170 && g>170 && Math.Min(r,g)-b>60);
                if (hit && ++count >= Math.Max(4,h/2)) return true;
            }
        }
        return false;
    }
}
'@

$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Media,ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$french = [Windows.Globalization.Language]::new('fr-FR')
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($french)
if (!$engine) {
    $english = [Windows.Globalization.Language]::new('en-US')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($english)
    if (!$engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
    if (!$engine) { throw 'Install French OCR in Windows Settings > Language options.' }
    [Console]::Error.WriteLine("French OCR unavailable. Using $($engine.RecognizerLanguage.LanguageTag).")
}
$maxSize = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
$asTask = $asTask.MakeGenericMethod([Windows.Media.Ocr.OcrResult])

function New-OcrSegment($view, $part) {
    $sx = $view.Width / $view.ScanWidth
    $sy = $view.Height / $view.ScanHeight
    $width = $part.right - $part.x
    $height = $part.bottom - $part.y
    @{
        text = $part.text
        x = [int]($part.x * $sx)
        y = [int]($part.y * $sy)
        w = [int]($width * $sx)
        h = [int]($height * $sy)
        yellow = $part.yellow
        checked = $view.HasColor($part.x, $part.y, $width, $height, $true)
    }
}

function Read-DofusView($view) {
    $buffer = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($view.ForOcr())
    $bitmap = [Windows.Graphics.Imaging.SoftwareBitmap]::CreateCopyFromBuffer(
        $buffer, [Windows.Graphics.Imaging.BitmapPixelFormat]::Gray8, $view.ScanWidth,
        $view.ScanHeight, [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)
    try {
        $task = $asTask.Invoke($null, @($engine.RecognizeAsync($bitmap)))
        $result = $task.GetAwaiter().GetResult()
        foreach ($line in $result.Lines) {
            $part = $null
            foreach ($word in $line.Words) {
                $r = $word.BoundingRect
                # Separate adjacent tabs, labels and level columns on the same baseline.
                if ($part -and ($r.X - $part.right) -gt (1.5 * $r.Height)) {
                    New-OcrSegment $view $part
                    $part = $null
                }
                if (!$part) {
                    $part = @{ text = $word.Text; x = $r.X; y = $r.Y; right = $r.X + $r.Width
                        bottom = $r.Y + $r.Height
                        yellow = $view.HasColor($r.X, $r.Y, $r.Width, $r.Height, $false) }
                } else {
                    $part.text += ' ' + $word.Text
                    $part.right = $r.X + $r.Width
                    $part.y = [Math]::Min($part.y, $r.Y)
                    $part.bottom = [Math]::Max($part.bottom, $r.Y + $r.Height)
                }
            }
            if ($part) { New-OcrSegment $view $part }
        }
    } finally { $bitmap.Dispose() }
}

$oldDpi = [DofusView]::SetThreadDpiAwarenessContext([IntPtr](-4))
try {
    do {
        $frame = [DofusView]::Capture($Character, $maxSize)
        if ($frame) {
            $lines = @(Read-DofusView $frame)
            if ($frame.Current()) {
                $record = @{ title=$frame.Title; width=$frame.Width; height=$frame.Height; lines=$lines }
                [Console]::WriteLine(($record | ConvertTo-Json -Depth 5 -Compress))
            }
            $frame = $null
        }
        if (!$Once) { Start-Sleep -Milliseconds $IntervalMs }
    } while (!$Once)
} finally {
    if ($oldDpi -ne [IntPtr]::Zero) { $null = [DofusView]::SetThreadDpiAwarenessContext($oldDpi) }
}
