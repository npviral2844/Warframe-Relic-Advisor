# Regenerates tests/fixtures/ocr/*.bmp.gz: synthetic 2560x64 reward-name bands in the exact format geometry.band() produces
# (gold text, slot s at x = 639 + 323*s). Text is drawn without anti-aliasing so the helper's colour test sees exact pixels.
# Requires Windows PowerShell 5.1 + System.Drawing. Output is compressed afterwards by make_ocr_fixtures.py (mtime=0).
param([Parameter(Mandatory)][string]$Out)
Add-Type -AssemblyName System.Drawing
function New-Band($items, [string]$file) {
  $bmp = New-Object System.Drawing.Bitmap 2560,64,([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.Clear([System.Drawing.Color]::Black)
  $g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::SingleBitPerPixelGridFit
  $font = New-Object System.Drawing.Font('Segoe UI', 15, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Pixel)
  $brush = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(255,194,169,92))
  foreach($it in $items){
    $x0 = 639 + 323*($it.slot-1)
    $g.DrawString($it.top, $font, $brush, [single]($x0 + $it.x), [single]6)
    if($it.bottom){ $g.DrawString($it.bottom, $font, $brush, [single]($x0 + $it.bx), [single]36) }
  }
  $g.Dispose(); $bmp.Save($file, [System.Drawing.Imaging.ImageFormat]::Bmp); $bmp.Dispose()
}
function I($slot,$top,$bottom=$null,$x=20,$bx=61){ [pscustomobject]@{slot=$slot;top=$top;bottom=$bottom;x=$x;bx=$bx} }
$N='Nova Prime Systems'; $M='Mag Prime Chassis'; $R='Rhino Prime Chassis'; $V='Volt Prime Neuroptics'
New-Band @((I 1 $N)) "$Out\band-1.bmp"
New-Band @((I 1 $N),(I 2 $M)) "$Out\band-2.bmp"
New-Band @((I 1 $N),(I 2 $M),(I 3 $R)) "$Out\band-3.bmp"
New-Band @((I 1 $N),(I 2 $M),(I 3 $R),(I 4 $V)) "$Out\band-4.bmp"
New-Band @((I 1 $N),(I 2 $M),(I 4 $V)) "$Out\band-2-extra-ink-slot4.bmp"
New-Band @((I 1 $N),(I 2 $M),(I 3 'Zzzz Unknown Thing')) "$Out\band-2-unknown-slot3.bmp"
New-Band @((I 1 $N),(I 2 $N),(I 3 $M)) "$Out\band-3-duplicate.bmp"
New-Band @((I 1 $N),(I 2 'Qqqq Unlisted Part')) "$Out\band-2-unknown-slot2.bmp"
New-Band @((I 1 $N),(I 2 'Forma' 'Blueprint' 20 61)) "$Out\band-2-forma.bmp"
New-Band @((I 1 '2 X Forma' 'Blueprint' 20 38),(I 2 $M)) "$Out\band-2-forma2.bmp"
# --- full catalog names (as in the real catalog, which carries the "Blueprint" suffix; the game wraps it onto a second line) ---
$A='Acceltra Prime Barrel'
function B($slot,$top){ I $slot $top 'Blueprint' 20 61 }
New-Band @((I 1 $A)) "$Out\full-1.bmp"
New-Band @((I 1 $A),(B 2 'Nova Prime Systems')) "$Out\full-2.bmp"
New-Band @((I 1 $A),(B 2 'Nova Prime Systems'),(B 3 'Mag Prime Chassis')) "$Out\full-3.bmp"
New-Band @((I 1 $A),(B 2 'Nova Prime Systems'),(B 3 'Mag Prime Chassis'),(B 4 'Volt Prime Neuroptics')) "$Out\full-4.bmp"
New-Band @((I 1 $A),(I 2 $A),(B 3 'Nova Prime Systems')) "$Out\full-3-duplicate.bmp"
New-Band @((I 1 $A),(I 2 'Forma' 'Blueprint' 20 61)) "$Out\full-2-forma.bmp"
New-Band @((I 1 'Nova Prime Systems'),(I 2 $A)) "$Out\full-2-suffixless-label.bmp"
