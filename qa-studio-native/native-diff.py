#!/usr/bin/env python3
"""Compare exact saved Swift decoder and candidate app adapter using compiled app Rust library."""
import argparse, hashlib, json, os, platform, plistlib, random, statistics, struct, subprocess, sys
from pathlib import Path
from types import SimpleNamespace

def run(args, **kw):
    return subprocess.run([str(x) for x in args], check=True, **kw)

def git_blob(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()

def extract(text, head):
    start = text.index(head)
    indent = text[text.rindex('\n',0,start)+1:start]
    return text[start:text.index('\n'+indent+'}',start)+len(indent)+2].replace('package static func','static func')

def frame(cases):
    return b''.join(struct.pack('<I', len(case)) + case for case in cases)

def records(data):
    cursor=0
    while cursor<len(data):
        start=cursor; n=struct.unpack_from('<I',data,cursor)[0]; cursor+=4
        for _ in range(0 if n==0xffffffff else n*2):
            size=struct.unpack_from('<I',data,cursor)[0]; cursor+=4+size
        yield data[start:cursor]
    assert cursor==len(data)

def frames(data):
    cursor=0
    while cursor<len(data):
        n=struct.unpack_from('<I',data,cursor)[0]; cursor+=4
        yield data[cursor:cursor+n]; cursor+=n
    assert cursor==len(data)

def summary(vals):
    s=sorted(vals); return dict(median_ns=int(statistics.median(vals)),p95_ns=s[len(s)*95//100],min_ns=s[0],max_ns=s[-1])

def peak_run(binary, style, fixture):
    args=[str(binary),'single',style,str(fixture),'25']
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        class MemoryCounters(ctypes.Structure):
            _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD),
                *[(n,ctypes.c_size_t) for n in ('PeakWorkingSetSize','WorkingSetSize',
                    'QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage',
                    'QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]]
        proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        stdout,stderr=proc.communicate()
        assert proc.returncode==0,stderr
        stats=MemoryCounters();stats.cb=ctypes.sizeof(stats)
        get=ctypes.windll.psapi.GetProcessMemoryInfo
        get.argtypes=[wintypes.HANDLE,ctypes.POINTER(MemoryCounters),wintypes.DWORD]
        get.restype=wintypes.BOOL
        assert get(wintypes.HANDLE(int(proc._handle)),ctypes.byref(stats),stats.cb)
        peak=stats.PeakWorkingSetSize
    else:
        import tempfile
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            proc=subprocess.Popen(args,stdout=output,stderr=errors)
            _,status,usage=os.wait4(proc.pid,0)
            proc.returncode=os.waitstatus_to_exitcode(status)
            errors.seek(0)
            assert proc.returncode==0,errors.read().decode(errors='replace')
            output.seek(0);stdout=output.read().decode()
            peak=usage.ru_maxrss*(1 if platform.system()=='Darwin' else 1024)
    lines=stdout.strip().splitlines()
    if platform.system()=='Linux':
        assert len(lines)==2 and lines[1].startswith('peak_rss_bytes='),lines
        peak=int(lines[1].split('=',1)[1])
    return dict(times_ns=list(map(int,lines[0].split(','))),peak_rss_bytes=peak)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--repo',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--swiftc',default='swiftc')
    parser.add_argument('--count',type=int,default=100000)
    parser.add_argument('--bench-only',action='store_true')
    parser.add_argument('--library-path',type=Path)
    parser.add_argument('--library-name',default='loom_bridge')
    parser.add_argument('--reference',type=Path,help='optional exact original Swift source when testing a detached candidate')
    opt=parser.parse_args()
    root,out=opt.repo.resolve(),opt.out.resolve();out.mkdir(parents=True,exist_ok=True)
    version=run([opt.swiftc,'--version'],capture_output=True,text=True).stdout
    print(platform.platform(),platform.machine(),version,flush=True)
    (out/'environment.txt').write_text(platform.platform()+'\n'+platform.machine()+'\n'+version,encoding='utf-8')
    extract_path=root/'packages/AssistantStudio/Sources/StudioCore/StudioSnapshot.swift'
    old=opt.reference.read_bytes() if opt.reference else run(['git','-C',root,'show','f16deaa131d8bd1bcca7ccf818e31f2e2a46a29d'],capture_output=True).stdout
    assert git_blob(old)=='f16deaa131d8bd1bcca7ccf818e31f2e2a46a29d'
    draft=(root/'packages/AssistantStudio/Sources/StudioCore/DraftStore.swift').read_bytes()
    assert git_blob(draft)=='7de0a3779383561155f9d70f89cdc52a1d6c21af'
    source=extract_path.read_text(encoding='utf-8')
    assert 'telegram_studio_snapshot_ranges' in source and 'private static func integer' not in source
    old=old.decode()
    reference='''import Foundation
enum DraftStore {
    static let maxFileBytes = 128 * 1024
    static let maxAssetBytes = 4 << 20
    static let maxFiles = 192
    static let maxTotalBytes = 16 << 20
    static let assetExtensions = Set(["png", "jpg", "jpeg", "usdz", "obj", "glb", "gltf", "wav", "caf", "m4a", "aac"])
    static func fileLimit(for path: String) -> Int { path.hasPrefix("assets/") ? maxAssetBytes : maxFileBytes }
    ALLOWED
}
enum StudioReference {
    static let maximumBytes = DraftStore.maxTotalBytes + (64 << 10)
    DECODE
    INTEGER
}
'''
    reference=reference.replace('ALLOWED',extract(draft.decode(),'package static func allowedPath')).replace('DECODE',extract(old,'package static func decode(')).replace('INTEGER',extract(old,'private static func integer('))
    adapter='import Foundation\nimport TelegramRust\nenum StudioSnapshot {\n    static let maximumBytes = DraftStore.maxTotalBytes + (64 << 10)\n'+extract(source,'package static func decode(')+'\n}\n'
    (out/'reference.swift').write_text(reference,encoding='utf-8'); (out/'candidate.swift').write_text(adapter,encoding='utf-8')
    obj='.obj' if os.name=='nt' else '.o'; exe='.exe' if os.name=='nt' else ''
    base=root/'packages/TelegramRust/Sources'; cmod=base/'CTelegramRust'
    flags=[opt.swiftc,'-Osize','-whole-module-optimization','-module-cache-path',out/'module-cache']
    bridge=out/('TelegramRust'+obj)
    run([*flags,'-parse-as-library','-module-name','TelegramRust','-emit-object','-emit-module','-emit-module-path',out/'TelegramRust.swiftmodule','-I',cmod,base/'TelegramRust/TelegramRust.swift','-o',bridge])
    library=(opt.library_path or root/'rust/app/build').resolve()
    assert any(library.glob('*'+opt.library_name+'*')), 'build real Rust application library first'
    link=['-L',library,'-l'+opt.library_name]
    if platform.system()=='Darwin': link+=['-Xlinker','-rpath','-Xlinker',library]
    if os.name=='nt': link+=['-lntdll','-luserenv','-lws2_32','-ldbghelp']
    binary=out/('compare'+exe); driver=Path(__file__).with_name('driver.swift')
    # Swift executable top-level code must be named main.swift.
    (out/'main.swift').write_bytes(driver.read_bytes())
    run([*flags,'-I',out,'-I',cmod,bridge,out/'reference.swift',out/'candidate.swift',out/'main.swift',*link,'-o',binary])
    generator=(root/'rust/studio-snapshot/compare.py').read_text(encoding='utf-8')
    env=dict(args=SimpleNamespace(count=opt.count),rng=random.Random(1),random=random,plistlib=plistlib)
    exec(generator[generator.index('PARTS ='):generator.index('def answers(')],env)
    sha=hashlib.sha256(); count=accepted=rewritten=0
    def compare(batch):
        nonlocal count,accepted
        data=frame(batch)
        x=run([binary,'oracle','swift'],input=data,capture_output=True).stdout
        y=run([binary,'oracle','rust'],input=data,capture_output=True).stdout
        if x!=y:
            (out/'mismatch-input.bin').write_bytes(data); (out/'mismatch-swift.bin').write_bytes(x); (out/'mismatch-rust.bin').write_bytes(y)
            raise AssertionError('Swift versus Rust bridge mismatch')
        rr=list(records(x))
        assert len(rr)==len(batch)
        accepted+=sum(v[:4]!=b'\xff'*4 for v in rr);count+=len(batch);sha.update(x)
    if not opt.bench_only:
        for case in env['edges'](): compare([case])
        batch=[]; seed_inputs=[]
        for case in env['inputs']():
            batch.append(case)
            if len(seed_inputs)<20000: seed_inputs.append(case)
            if len(batch)==1000: compare(batch);batch=[]
        if batch: compare(batch)
        # The original comparison also passes PropertyListEncoder outputs through the decoder.
        for i in range(0,len(seed_inputs),200):
            written=run([binary,'write','swift'],input=frame(seed_inputs[i:i+200]),capture_output=True).stdout
            batch=list(frames(written));rewritten+=len(batch);compare(batch)
        print(f'{count} cases, {accepted} accepted, {count-accepted} refused, {rewritten} Swift-written, 0 mismatches, SHA256={sha.hexdigest()}',flush=True)
    samples={
        'small':{f'documents/{i}.loom': bytes([i])*3072 for i in range(8)},
        'medium':{f'documents/{i}.loom': bytes([i])*4096 for i in range(30)},
        'picture':{'assets/image.png': bytes(300*1024),**{f'documents/{i}.loom':bytes([i])*3072 for i in range(8)}},
        'many':{f'documents/{i}.loom':bytes([i])*8192 for i in range(192)},
        'large':{f'assets/{i}.png':bytes([i])*(360*1024) for i in range(40)},
        'single128k':{'assets/image.png':bytes(128*1024)},
        'single512k':{'assets/image.png':bytes(512*1024)},
        'single4m':{'assets/image.png':bytes(4<<20)},
        'max16m':{f'assets/{i}.png':bytes([i])*(4<<20) for i in range(4)},
    }
    bench={}
    for name,value in samples.items():
        fixture=out/(name+'.plist');fixture.write_bytes(plistlib.dumps(value,fmt=plistlib.FMT_BINARY))
        # Three alternating AB/BA runs. Keep every sample, not the fastest.
        runs=[]
        for _ in range(3):
            lines=run([binary,'paired','rust',fixture,101],capture_output=True,text=True).stdout.splitlines()
            a,b=[list(map(int,l.split(','))) for l in lines]
            assert len(a)==len(b)==101
            runs.append(dict(swift=summary(a),rust=summary(b),swift_raw=a,rust_raw=b))
        bench[name]=dict(bytes=fixture.stat().st_size,sha256=hashlib.sha256(fixture.read_bytes()).hexdigest(),runs=runs)
        print(name,[(q['swift']['median_ns'],q['rust']['median_ns'],q['swift']['p95_ns'],q['rust']['p95_ns']) for q in runs],flush=True)
        for style in ('swift','rust'):
            bench[name][style+'_fresh_process']=[peak_run(binary,style,fixture) for _ in range(3)]
        fixture.unlink()
    (out/'benchmark.json').write_text(json.dumps(bench,indent=2),encoding='utf-8')
if __name__=='__main__':main()
