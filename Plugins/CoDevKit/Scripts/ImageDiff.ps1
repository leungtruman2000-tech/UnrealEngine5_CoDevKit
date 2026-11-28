<#
.SYNOPSIS
    Pixel difference between two benchmark runs' screenshots, per shot — a visual-regression check for fixes.

.DESCRIPTION
    For each shot present in both runs: mean absolute difference (0-255, averaged over RGB) and the share of pixels
    differing by more than -Threshold. Temporal AA/upscaling makes even identical content differ slightly, so compare
    against a "noise" pair (two runs of the same map) — see Docs/Fix.md.

.EXAMPLE
    .\ImageDiff.ps1 -BenchDir <Project>\Saved\CoDevKit\Bench -A hk_orig_20261127_181949 -B hk_cdk_20261127_182039
#>
param(
    [Parameter(Mandatory = $true)][string]$BenchDir,
    [Parameter(Mandatory = $true)][string]$A,   # run basename (label_timestamp)
    [Parameter(Mandatory = $true)][string]$B,
    [int]$Threshold = 24
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing
if (-not ("CdkImageDiff" -as [type])) {
    Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @"
using System; using System.Drawing; using System.Drawing.Imaging; using System.Runtime.InteropServices;
public static class CdkImageDiff {
    public static double[] Diff(string pa, string pb, int threshold) {
        using (var a = new Bitmap(pa)) using (var b = new Bitmap(pb)) {
            if (a.Width != b.Width || a.Height != b.Height) return new double[] { -1, -1 };
            var r = new Rectangle(0, 0, a.Width, a.Height);
            var da = a.LockBits(r, ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
            var db = b.LockBits(r, ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
            int n = da.Stride * a.Height; var ba = new byte[n]; var bb = new byte[n];
            Marshal.Copy(da.Scan0, ba, 0, n); Marshal.Copy(db.Scan0, bb, 0, n);
            a.UnlockBits(da); b.UnlockBits(db);
            double sum = 0; long over = 0; long px = (long)a.Width * a.Height;
            for (int y = 0; y < a.Height; y++) {
                int row = y * da.Stride;
                for (int x = 0; x < a.Width; x++) {
                    int i = row + x * 3;
                    int d = (Math.Abs(ba[i] - bb[i]) + Math.Abs(ba[i + 1] - bb[i + 1]) + Math.Abs(ba[i + 2] - bb[i + 2])) / 3;
                    sum += d; if (d > threshold) over++;
                }
            }
            return new double[] { sum / px, 100.0 * over / px };
        }
    }
}
"@
}
Get-ChildItem $BenchDir -Filter "${A}_*.png" | Where-Object { $_.Name -notmatch '_(shadercomplexity|quadoverdraw|nanite-)' } | ForEach-Object {
    $shot = $_.Name.Substring($A.Length + 1) -replace '\.png$', ''
    $other = Join-Path $BenchDir "${B}_$shot.png"
    if (Test-Path $other) {
        $r = [CdkImageDiff]::Diff($_.FullName, $other, $Threshold)
        [pscustomobject]@{ Shot = $shot; MeanAbsDiff = [math]::Round($r[0], 2); PctPixelsOver = [math]::Round($r[1], 2) }
    }
} | Format-Table -AutoSize
