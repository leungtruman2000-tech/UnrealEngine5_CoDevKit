"""Reverse UTF-8-read-as-cp1252 mojibake in place: python demojibake.py <file>..."""
import sys

CP1252 = {}
for b in range(256):
    try:
        CP1252[bytes([b]).decode("cp1252")] = b
    except UnicodeDecodeError:
        CP1252[chr(b)] = b  # undefined cp1252 bytes round-trip as the same code point

for path in sys.argv[1:]:
    raw = open(path, "rb").read()
    had_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    out, i = [], 0
    # Re-encode runs of mojibake characters to bytes, then decode those bytes as UTF-8.
    buf = bytearray()
    def flush():
        if buf:
            try:
                out.append(buf.decode("utf-8"))
            except UnicodeDecodeError:
                out.append(buf.decode("cp1252", errors="replace"))
            buf.clear()
    for ch in text:
        if ord(ch) >= 0x80 and ch in CP1252:
            buf.append(CP1252[ch])
        else:
            flush()
            out.append(ch)
    flush()
    fixed = "".join(out)
    open(path, "w", encoding="utf-8", newline="").write(fixed)
    print(path, "fixed" if fixed != text else "unchanged", "(had BOM)" if had_bom else "")
