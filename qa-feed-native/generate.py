#!/usr/bin/env python3
from pathlib import Path
import base64
import hashlib
import json
import random
import struct
import sys

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
signature = base64.b64encode(bytes(range(64))).decode("ascii")
pre = '<?xml version="1.0" encoding="utf-8"?>\n<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle"><channel>'
post = "</channel></rss>\n"
limit = 8 << 20

def enclosure(build="105", version="12.4", system="linux-x64", url="https://updates.example.invalid/a?b=1&amp;c=&#x32;&#51;", length="4096", sig=signature, extra=""):
    return f'<enclosure sparkle:version="{build}" sparkle:shortVersionString="{version}" sparkle:os="{system}" url="{url}" length="{length}" sparkle:edSignature="{sig}" {extra}/>'

def item(e=None, notes="a &lt;b&gt;&#33;", minimum=" 11.0 ", desc=None):
    if e is None:
        e = enclosure()
    desc = f"<description>{notes}</description>" if desc is None else desc
    return f"<item><title>Telegram</title>{desc}<sparkle:minimumSystemVersion>{minimum}</sparkle:minimumSystemVersion>{e}</item>"

def rss(*rows):
    return pre + "".join(rows) + post

def data(value):
    return value.encode("utf-8") if isinstance(value, str) else value

def many(count, mix=False):
    return rss(*(item(enclosure(build=f"10.{i}", system=("linux-x64", "windows-x64", "macos-arm64")[i % 3],
                                extra='critical="true"' if i % 23 == 0 else ""),
                     desc=('<description><![CDATA[• Release<br>é&nbsp;😀\tภาษาไทย]]></description>'
                           if mix and i % 5 == 0 else None)) for i in range(count)))

def boundary(length, filler):
    prefix, end = data(pre) + b"<!--", b"-->" + data(item()) + data(post)
    assert len(prefix) + len(end) <= length and len(filler) == 1
    return prefix + filler * (length - len(prefix) - len(end)) + end

cases = []
def add(label, payload, expected=None):
    payload = data(payload)
    assert len(payload) <= limit
    cases.append((label, payload, expected))

add("fixture_basic", rss(item()), {"accepted": True, "count": 1, "build": "105", "notes": "a !", "url": "https://updates.example.invalid/a?b=1&c=23"})
add("fixture_empty", "<rss/>", {"accepted": True, "count": 0})
add("fixture_invalid_utf8", b"<\xff", {"accepted": False})
add("fixture_duplicate", "<rss a='0' a='1'/>", {"accepted": False})
add("fixture_cdata", rss(item(desc="<description><![CDATA[• First<br>&amp; second]]></description>")), {"accepted": True, "count": 1, "notes": "• First\n& second"})
add("fixture_comments", "<?xml version='1.0'?><!-- <item> --><rss a='>'><channel>\r\n" + item() + "</channel></rss>\n", {"accepted": True, "count": 1})
add("fixture_minimum", rss(item(minimum=" \t 11.2 \n")), {"accepted": True, "count": 1, "minimumSystem": "11.2"})
add("fixture_invalid_enclosure", rss(item(enclosure(length="0"))), {"accepted": True, "count": 0})
add("fixture_deltas", rss(item(f"<sparkle:deltas>{enclosure()}</sparkle:deltas>")), {"accepted": True, "count": 0})
add("fixture_invalid_entity", "<rss>&#xD800;</rss>", {"accepted": False})
for i, payload in enumerate(("", " \t\r\n", "   text", "text<rss/>", "<rss/>text", "<rss/><rss/>", "<rss><channel>",
                             "<rss></channel>", "<rss a=b/>", "<rss a='1/>", "<rss>&other;</rss>", "<rss>&amp</rss>",
                             "<!DOCTYPE rss><rss/>", "<rss><![CDATA[</rss>", "< rss/>", "<rss><!-- unterminated", "<rss><?p",
                             "<rss></rss   >", "<rss a ='1'/>", "<rss a= '1'/>", "<rss a='1' />",
                             "<rss\u0085a='1'/>", "<rss\u00a0a='1'/>", "<rss\u2003a='1'/>", "<rss\u200ba='1'/>",
                             "<é></e\u0301>", "<rss e\u0301='a' é='b'/>", "<\u212b></A\u030a>", "<👨‍👩‍👧‍👦/>",
                             "<日本語/>", "<﷽/>", "<١/>", "<a\u0301/>", "<\u0301/>", "<α β='γ'/>", "\ufeff<rss/>")):
    add(f"grammar_{i}", payload)
for i, atom in enumerate(("amp", "apos", "quot", "lt", "gt", "nbsp", "#0", "#+9", "#-0", "#-1", "#0010", "#9", "#x0",
                          "#X41", "#x+41", "#xD7FF", "#xD800", "#xDFFF", "#xE000", "#x10FFFF", "#x110000",
                          "#4294967295", "#4294967296", "#xFFFFFFFF", "#x100000000", "#x", "#", "#١", "AMP", "", "a&b")):
    add(f"entity_{i}", rss(item(notes=f"a &{atom}; b")))
for i, notes in enumerate(("a\u0327\u0301", "é e\u0301", "👩‍💻🇫🇮", "مرحبا ภาษาไทย 漢字", "<p>  One </p><div>Two  </DIV>",
                           "<BR\t/>x<br / >y</Li>", "<a title='>'>xy</a>", "&#39; &apos; &amp;amp; &lt;br&gt;", "     a      b",
                           "\t\t • a\u00a0• b\n\n", "é\r\n\r\n😀", "a\u0000b", "é&amp;😀")):
    add(f"notes_{i}", rss(item(desc=f"<description><![CDATA[{notes}]]></description>")))
for i, build in enumerate(("", ".", "1.", "1a", "-1", "1..2", "٣", "9223372036854775807", "9223372036854775808", "000.1", "1.0.0")):
    add(f"version_{i}", rss(item(enclosure(build=build))))
for i, length in enumerate(("", "0", "1", "+1", "-0", " 1", "1 ", "1.0", "9223372036854775807", "9223372036854775808", "١")):
    add(f"length_{i}", rss(item(enclosure(length=length))))
for i, url in enumerate(("", "https://", "https://example.invalid/a b", "a", "/relative/path", "file:///x", "https://例.example/😀",
                         "https://example.invalid/%zz", "myapp:x", "//example.invalid", "https://[::1]/a", "x:y&amp;q=z")):
    add(f"url_{i}", rss(item(enclosure(url=url))))
for i, sig in enumerate(("", signature, signature[:-1], signature + "=", signature.replace("A", "-", 1), signature[:10] + " " + signature[10:],
                         base64.b64encode(bytes(63)).decode(), base64.b64encode(bytes(65)).decode())):
    add(f"signature_shape_{i}", rss(item(enclosure(sig=sig))))
for i, payload in enumerate((b"\x80", b"\xc0\xaf", b"\xc2", b"\xe2\x82", b"\xf0\x9f\x98", b"\xed\xa0\x80", b"\xf4\x90\x80\x80",
                             b"<rss>\xff</rss>", b"<rss>\x00</rss>", b"<?xml\x00?><rss/>")):
    add(f"bytes_{i}", payload)
for depth in (1, 16, 512, 2048):
    add(f"depth_{depth}", "<x>" * depth + "</x>" * depth)
    add(f"depth_bad_{depth}", "<x>" * depth + "</x>" * (depth - 1))
sample = data(rss(item(), item(enclosure(build="9.9"))))
for i in range(len(sample) + 1):
    add(f"cut_{i}", sample[:i])

rng = random.Random(4493)
labels = ["v", "é", "e\u0301", "한국", "a_1", "x:node", "n.2", "𐐷", "٣", "bad name", "😀"]
fragments = ["a", "é", "漢字", "😎", "&amp;", "&#90;", "&o;", "<![CDATA[x <x>]]>", "<!-- comment -->", "<?step?>", "\r\n"]
for i in range(12000):
    if i % 3 == 0:
        value = bytearray(sample)
        for _ in range(rng.randint(1, 4)):
            p = rng.randrange(len(value))
            action = rng.randrange(3)
            if action == 0:
                value[p] = rng.randrange(256)
            elif action == 1:
                del value[p]
            else:
                value[p:p] = bytes([rng.randrange(256)])
        add(f"mutation_{i}", bytes(value))
    elif i % 3 == 1:
        name = rng.choice(labels)
        a = rng.choice(labels)
        content = "".join(rng.choices(fragments, k=rng.randrange(9)))
        payload = f"<{name} {a}='val'>{content}</{name}>"
        add(f"random_markup_{i}", rss(item(desc=f"<description>{payload}</description>")))
    else:
        build = ".".join(str(rng.randrange(65536)) for _ in range(rng.randint(1, 4)))
        notes = "".join(rng.choices(["word", "é", "漢", "&amp;", "😀", " "], k=rng.randrange(30)))
        extras = rng.choice(['', 'forbidden="true"', 'critical="true"', 'critical="false"'])
        length = str(rng.choice([rng.randrange(1 << 20), 0, -1, 1 << 40]))
        add(f"random_item_{i}", rss(item(enclosure(build=build, length=length, extra=extras), notes=notes)))
for size in (1 << 20, limit - 256, limit):
    add(f"boundary_{size}", boundary(size, b"x"), {"accepted": True, "count": 1})
add("boundary_late_invalid", boundary(limit - 256, b"x")[:-8] + b"<bad", {"accepted": False})
with (out / "corpus.bin").open("wb") as stream, (out / "cases.jsonl").open("w", encoding="utf-8") as manifest:
    for label, payload, expected in cases:
        stream.write(struct.pack("<I", len(payload)))
        stream.write(payload)
        manifest.write(json.dumps({"name": label, "size": len(payload), "expected": expected}, ensure_ascii=False) + "\n")

benchmarks = (
    ("ordinary_8", data(many(8)), 40, 8),
    ("large_256", data(many(256, True)), 4, 256),
    ("dense_4096", data(many(4096, True)), 1, 4096),
    ("near_feed_cap_comment", boundary(limit - 256, b"x"), 1, 1),
    ("near_feed_cap_invalid_late", boundary(limit - 256, b"x")[:-8] + b"<bad", 1, -1),
)
with (out / "benchmarks.tsv").open("w", encoding="utf-8") as manifest:
    for name, payload, loops, expected in benchmarks:
        (out / (name + ".xml")).write_bytes(payload)
        manifest.write(f"{name}\t{len(payload)}\t{loops}\t{expected}\n")

p = out / "corpus.bin"
print(f"corpus_cases={len(cases)} bytes={p.stat().st_size} sha256={hashlib.file_digest(p.open('rb'), 'sha256').hexdigest()}")
