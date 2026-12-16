"""Extract text cleanly from a local PDF or image file using PyMuPDF/Pillow,
with Windows native WinRT OCR and Linux Tesseract fallback."""
import os
import shutil
import subprocess
import sys
import tempfile

_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff")


def _run_winrt_ocr_dir(img_dir: str, pattern: str = "page_*.png") -> str:
    if sys.platform != "win32":
        return ""
    out_txt = os.path.join(img_dir, "ocr_out.txt")
    ps1_path = os.path.join(img_dir, "run_ocr.ps1")
    ps_script = f'''
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*'
}}) | Select-Object -First 1

function Await-WinRT($op, [Type]$resultType) {{
    $t = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))
    $t.Wait()
    return $t.Result
}}

$engine = $null
try {{
    $pt = [Windows.Globalization.Language]::new("pt-BR")
    if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($pt)) {{
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($pt)
    }}
}} catch {{}}
if ($null -eq $engine) {{
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}}
if ($null -eq $engine) {{
    throw "No WinRT OCR engine available"
}}

$sb = [System.Text.StringBuilder]::new()
$files = Get-ChildItem -Path '{img_dir.replace("'", "''")}' -Filter "{pattern}" | Sort-Object Name
foreach ($f in $files) {{
    $sf = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync($f.FullName)) ([Windows.Storage.StorageFile])
    $stream = Await-WinRT ($sf.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await-WinRT ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await-WinRT ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    if ($res -and $res.Text) {{
        $null = $sb.AppendLine($res.Text)
    }}
    if ($stream) {{ $stream.Dispose() }}
}}
[System.IO.File]::WriteAllText('{out_txt.replace("'", "''")}', $sb.ToString(), [System.Text.UTF8Encoding]::new($false))
'''
    with open(ps1_path, "w", encoding="utf-8") as pf:
        pf.write(ps_script)

    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps1_path],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode == 0 and os.path.exists(out_txt):
        with open(out_txt, "r", encoding="utf-8") as f:
            return f.read()
    if proc.stderr:
        print(f"[pdf_extract] winrt ocr stderr: {proc.stderr.strip()[:300]}", file=sys.stderr)
    return ""


def _run_tesseract_dir(img_dir: str) -> str:
    tess = shutil.which("tesseract")
    if not tess:
        return ""
    parts = []
    for fn in sorted(os.listdir(img_dir)):
        if not fn.lower().endswith(".png"):
            continue
        p = os.path.join(img_dir, fn)
        for lang_args in (["-l", "por+eng"], ["-l", "eng"], []):
            try:
                proc = subprocess.run([tess, p, "stdout", *lang_args], capture_output=True, text=True, timeout=60)
                if proc.returncode == 0 and proc.stdout.strip():
                    parts.append(proc.stdout)
                    break
            except Exception:
                pass
    return "\n".join(parts)


def _ocr_dir(img_dir: str) -> str:
    if sys.platform == "win32":
        txt = _run_winrt_ocr_dir(img_dir)
        if txt.strip():
            return txt
    return _run_tesseract_dir(img_dir)


def _select_ocr_page_indices(total_pages: int, max_pages: int = 25) -> list[int]:
    if total_pages <= max_pages:
        return list(range(total_pages))
    head = 15
    tail = max_pages - head
    return list(range(head)) + list(range(total_pages - tail, total_pages))


def _ocr_pdf(pdf_path: str, max_pages: int = 25) -> str:
    try:
        import fitz
        doc = fitz.open(pdf_path)
    except Exception:
        return ""
    try:
        indices = _select_ocr_page_indices(len(doc), max_pages=max_pages)
        if not indices:
            return ""
        with tempfile.TemporaryDirectory(prefix="radar_ocr_") as tmpdir:
            for idx in indices:
                pix = doc[idx].get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False)
                pix.save(os.path.join(tmpdir, f"page_{idx + 1:04d}.png"))
            return _ocr_dir(tmpdir)
    except Exception as e:
        print(f"[pdf_extract] pdf ocr error: {e}", file=sys.stderr)
        return ""
    finally:
        try:
            doc.close()
        except Exception:
            pass


def _ocr_image(img_path: str) -> str:
    try:
        from PIL import Image
        with tempfile.TemporaryDirectory(prefix="radar_imgocr_") as tmpdir:
            im = Image.open(img_path)
            if getattr(im, "mode", "") not in ("RGB", "L"):
                im = im.convert("RGB")
            w, h = im.size
            if w < 100 or h < 40:
                return ""
            if w < 1200:
                scale = min(3.0, 1400.0 / max(1, w))
                im = im.resize((int(w * scale), int(h * scale)))
            im.save(os.path.join(tmpdir, "page_0001.png"), format="PNG")
            return _ocr_dir(tmpdir)
    except Exception as e:
        print(f"[pdf_extract] image ocr error: {e}", file=sys.stderr)
        return ""


def main() -> int:
    if len(sys.argv) < 3:
        return 2
    in_path = sys.argv[1]
    out_path = sys.argv[2]
    is_img = ("--image" in sys.argv[3:]) or in_path.lower().endswith(_IMAGE_EXTS)

    text = ""
    if is_img:
        text = _ocr_image(in_path)
    else:
        try:
            import fitz
            doc = fitz.open(in_path)
            pages = [page.get_text("text") or "" for page in doc]
            doc.close()
            text = "\n".join(pages)
        except Exception:
            try:
                from pypdf import PdfReader
                reader = PdfReader(in_path)
                text = "\n".join((p.extract_text() or "") for p in reader.pages)
            except Exception as e:
                print(f"[pdf_extract] error: {e}", file=sys.stderr)
                return 1

        if len(text.strip()) < 80:
            ocr_txt = _ocr_pdf(in_path)
            if len(ocr_txt.strip()) > len(text.strip()):
                text = ocr_txt

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
