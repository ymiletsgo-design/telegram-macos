#!/usr/bin/env python3
import argparse, hashlib, json, os, platform, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
BASE = 'e1f8504f12836bcf34af1a6f8b1afd3240231a1d'
SOURCES = {
    'UpdateFeedReader.swift': ('packages/FoundationUtils/Sources/AppUpdates/UpdateFeedReader.swift', '18e9399648438c28f2ceb9bb51f209308673bb6a'),
    'UpdateItem.swift': ('packages/FoundationUtils/Sources/AppUpdates/UpdateItem.swift', '34e0f17911214eb97e0924e1306f71a058fcae78'),
    'UpdateDownload.swift': ('packages/FoundationUtils/Sources/FoundationUtils/UpdateDownload.swift', '4cd6f35aefedd653a99738c7cf7778420fec2d58'),
}

def command(args, **kw):
    return subprocess.run([str(x) for x in args], check=True, **kw)

def blob(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()

def main():
    ap = argparse.ArgumentParser(description='Native Swift versus Rust exact app-reader differential; no app/network/update installation.')
    ap.add_argument('--repo', required=True, type=Path, help='complete candidate checkout, with approved stage1 + switch v2')
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--swiftc', default='swiftc')
    ap.add_argument('--library-path', type=Path, help='directory containing already compiled official loom_bridge library (default repo/rust/app/build)')
    ap.add_argument('--library-name', default='loom_bridge')
    ap.add_argument('--fixture-only', action='store_true', help='reproduce just 69 reference inputs without generating full differential corpora')
    opt = ap.parse_args()
    root, out = opt.repo.resolve(), opt.out.resolve()
    src = out / 'source'; src.mkdir(parents=True, exist_ok=True)
    app = root / 'packages/FoundationUtils/Sources/AppUpdates'
    assert not (app / 'UpdateFeedReader.swift').exists(), 'old Swift parser still present in switch candidate'
    assert 'telegram_update_feed_read' in (app / 'UpdateItem.swift').read_text(encoding='utf-8'), 'not the switch candidate'
    version = command([opt.swiftc, '--version'], capture_output=True, text=True).stdout
    print(platform.platform(), platform.machine(), version, flush=True)
    (out / 'environment.txt').write_text(platform.platform()+'\n'+platform.machine()+'\n'+version, encoding='utf-8')
    for name, (path, expected) in SOURCES.items():
        data = command(['git', '-C', root, 'show', f'{BASE}:{path}'], capture_output=True).stdout
        assert blob(data) == expected, name
        (src / name).write_bytes(data)
    download = (src / 'UpdateDownload.swift').read_text(encoding='utf-8')
    i = download.index('    public static func plainText('); j = download.index('\n    }\n}', i)+len('\n    }')
    (src / 'FoundationUtils.swift').write_text('import Foundation\n\npublic enum UpdateFeed {\n'+download[i:j]+'\n}\n', encoding='utf-8')
    is_windows = os.name == 'nt'; exe = '.exe' if is_windows else ''; obj = '.obj' if is_windows else '.o'
    flags = [opt.swiftc, '-Osize', '-whole-module-optimization', '-module-cache-path', out/'module-cache']
    def module(name, file, *extra):
        o = out/(name+obj)
        command([*flags, '-parse-as-library', '-module-name', name, '-emit-object', '-emit-module', '-emit-module-path', out/(name+'.swiftmodule'), *extra, file, '-o', o]); return o
    foundation = module('FoundationUtils', src/'FoundationUtils.swift')
    original = out/('reference'+exe); candidate = out/('candidate'+exe)
    if opt.fixture_only:
        # No special reduced reference semantics; select the committed input rows below.
        fixture = root/'rust/update-feed/tests/fixtures/swift.tsv'
        import struct
        (out/'golden.bin').write_bytes(b''.join(struct.pack('<I', len(x))+x for line in fixture.read_text().splitlines() for x in [bytes.fromhex(line.partition('\t')[0])]))
        cases=['golden']
    else:
        command([sys.executable, HERE/'generate.py', out]); command([sys.executable, HERE/'edge-corpus.py', out]); cases=['corpus','edge']
    command([*flags, '-I', out, foundation, src/'UpdateFeedReader.swift', src/'UpdateItem.swift', HERE/'main.swift', '-o', original])
    base = root/'packages/TelegramRust/Sources'; cmod = base/'CTelegramRust'
    bridge = module('TelegramRust',base/'TelegramRust/TelegramRust.swift','-I',cmod)
    library = (opt.library_path or root/'rust/app/build').resolve()
    assert any(library.glob('*'+opt.library_name+'*')), f'compiled library missing in {library}'
    link=['-L', library, '-l'+opt.library_name]
    if platform.system() == 'Darwin': link += ['-Xlinker','-rpath','-Xlinker',library]
    if is_windows: link += ['-lntdll','-luserenv','-lws2_32','-ldbghelp']
    command([*flags,'-I',out,'-I',cmod,foundation,bridge,app/'UpdateItem.swift',HERE/'main.swift',*link,'-o',candidate])
    for name in cases:
        input=out/(name+'.bin'); left=out/(name+'.swift.jsonl'); right=out/(name+'.rust.jsonl')
        for binary, result in ((original,left),(candidate,right)):
            with result.open('wb') as f: command([binary,'oracle',input], stdout=f, timeout=600)
        a,b = left.read_bytes().replace(b'\r\n',b'\n'),right.read_bytes().replace(b'\r\n',b'\n')
        aa,bb=a.splitlines(),b.splitlines()
        assert len(aa)==len(bb), f'{name} record count mismatch'
        mismatches=[i for i,(l,r) in enumerate(zip(aa,bb)) if json.loads(l)!=json.loads(r)]
        print(f'{name}: {len(aa)} results; {len(mismatches)} mismatches; byte_equal={a==b}; SHA256={hashlib.sha256(a).hexdigest()}',flush=True)
        if mismatches: raise SystemExit(f'first differential failures in {name}: {mismatches[:20]} (retain both JSONL logs)')
        assert a==b, f'{name} native serialized bytes differ even though decoded JSON values match'

if __name__ == '__main__': main()
