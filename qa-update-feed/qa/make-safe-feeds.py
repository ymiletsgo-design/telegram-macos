#!/usr/bin/env python3
import argparse, base64, json, plistlib, subprocess, tempfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

CAP = 8 << 20
SIGNATURE_MARKER = b'<!-- sparkle-signatures:\n'


def run(*args, **kw):
    return subprocess.run([str(x) for x in args], check=True, **kw)


def make_key(openssl, private, public):
    run(openssl,'genpkey','-algorithm','ED25519','-out',private)
    run(openssl,'pkey','-in',private,'-pubout','-out',public)
    der=run(openssl,'pkey','-in',private,'-pubout','-outform','DER',capture_output=True).stdout
    assert der.startswith(bytes.fromhex('302a300506032b6570032100')) and len(der)==44
    return base64.b64encode(der[-32:]).decode()


def main():
    a=argparse.ArgumentParser(description='Only generate offline synthetic feeds and plist copies; never launch or install anything.')
    a.add_argument('--out',required=True,type=Path,help='new (not existing) output directory outside any real app')
    a.add_argument('--base-plist',required=True,type=Path,help='Info.plist from freshly built disposable portable TelegramHost')
    a.add_argument('--system',required=True,choices=('macos-arm64','macos-x64','windows-arm64','windows-x64','linux-arm64','linux-x64'))
    a.add_argument('--openssl',default='openssl')
    opt=a.parse_args(); out=opt.out.resolve(); out.mkdir(parents=True,exist_ok=False)
    assert opt.base_plist.resolve().is_file()
    base=plistlib.loads(opt.base_plist.read_bytes())
    xmlsig=base64.b64encode(bytes(64)).decode()
    # The update archive cannot exist. All usable builds are at or below installed build 100.
    absent=(out/'never-requested-archive').as_uri()
    def enclosure(build: int):
        assert 0<build<=100
        return f'<enclosure sparkle:version="{build}" sparkle:shortVersionString="1.0" sparkle:os={quoteattr(opt.system)} url={quoteattr(absent)} length="1" sparkle:edSignature="{xmlsig}"/>'
    def xml(body): return ('<rss><channel>'+body+'</channel></rss>\n').encode('utf-8')
    old=xml('<item><description>café &amp; notes<![CDATA[<br>Привет • 🙂]]></description>'+enclosure(99)+'</item><item>'+enclosure(100)+'</item>')
    cases={
        'accepted-old':(old,'good','uptodate',''),
        'accepted-empty':(xml('<item><enclosure/></item>'),'good','uptodate',''),
        'signed-malformed':(b'<rss><channel>','good','failed','An error occurred while parsing the signed update feed'),
        'bad-signature':(old,'stranger','failed','The update feed signature is not valid'),
        'unsigned':(old,None,'failed','The update feed signature is not valid'),
        'over-cap':(b'x'*(CAP+1),None,'failed','The update feed is not a regular file of the allowed size'),
    }
    with tempfile.TemporaryDirectory(prefix='qa-fake-key-') as name:
        scratch=Path(name); good=scratch/'good.pem'; gp=scratch/'good-public.pem'; bad=scratch/'bad.pem'; bp=scratch/'bad-public.pem'
        key=make_key(opt.openssl,good,gp); make_key(opt.openssl,bad,bp)
        near=b'<!--'+b'x'*(CAP-256-len(old)-7)+b'-->'+old
        cases['signed-near-cap']=(near,'good','uptodate','')
        results=[]
        for name,(content,who,status,error) in cases.items():
            target=out/(name+'.xml'); data=content
            if who:
                secret,pub = (good,gp) if who=='good' else (bad,bp)
                source=scratch/'payload'; source.write_bytes(content); signature=scratch/'signature'
                run(opt.openssl,'pkeyutl','-sign','-rawin','-inkey',secret,'-in',source,'-out',signature)
                run(opt.openssl,'pkeyutl','-verify','-rawin','-pubin','-inkey',pub,'-in',source,'-sigfile',signature,stdout=subprocess.DEVNULL)
                raw=signature.read_bytes(); assert len(raw)==64
                if who=='stranger':
                    result=subprocess.run([opt.openssl,'pkeyutl','-verify','-rawin','-pubin','-inkey',str(gp),'-in',str(source),'-sigfile',str(signature)],capture_output=True)
                    assert result.returncode!=0
                data=content+SIGNATURE_MARKER+b'edSignature: '+base64.b64encode(raw)+b'\nlength: '+str(len(content)).encode()+b'\n-->\n'
            assert (len(data)>CAP)==(name=='over-cap')
            target.write_bytes(data)
            info=dict(base, CFBundleVersion='100', SUFeedURL=target.as_uri(), SUPublicEDKey=key)
            info['TelegramDisableUpdateChannel']=True
            p=out/(name+'.plist'); p.write_bytes(plistlib.dumps(info,sort_keys=False))
            results.append({'case':name,'plist':str(p),'feed':str(target),'feedBytes':len(data),'status':status,'error':error})
    (out/'expectations.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
    print(json.dumps(results,indent=2))

if __name__=='__main__': main()
