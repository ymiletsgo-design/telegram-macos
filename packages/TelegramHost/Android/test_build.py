"""Linux host/script regression. SDK/Swift/Rust/signing tools are controlled seams.
ImageMagick, shell, host CPU/path discovery and original icon are real.
The fixture output is NOT a real APK and is discarded with the temporary tree.
"""
import hashlib,json,os,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path

HERE=Path(__file__).resolve().parent
SCRIPT=Path(os.environ.get('ANDROID_BUILD_TEST_SCRIPT',HERE/'build.sh')).resolve()
ICON=Path(os.environ.get('ANDROID_BUILD_TEST_ICON',HERE.parents[2]/'Telegram-Mac/Assets.xcassets/AppIcon.appiconset/Logo_512.png')).resolve()
DENSITIES={'mdpi':48,'hdpi':72,'xhdpi':96,'xxhdpi':144,'xxxhdpi':192}
VERSION='swift-6.4.4-RELEASE_android.artifactbundle/swift-android/swift-resources/usr/lib/swift-aarch64/android'
SCRIPT_TOOL='''#!/usr/bin/env python3
import json,os,shutil,subprocess,sys,zipfile
from pathlib import Path
kind=Path(sys.argv[0]).name;args=sys.argv[1:]
with open(os.environ['TEST_LOG'],'a') as f:f.write(json.dumps({'tool':kind,'argv':args,'cwd':os.getcwd(),'env':{k:os.environ.get(k) for k in ('ANDROID_HOME','ANDROID_NDK_HOME','JAVA_HOME','RUSTUP_TOOLCHAIN','LOOM_PORTABLE','TELEGRAM_ENGINE','CLIENT_NATIVE_LIBRARY','LOOM_ANDROID_HOST')}})+'\\n')
def value(flag):return Path(args[args.index(flag)+1])
if kind=='swift' and '--show-bin-path' in args:print(os.environ['TEST_PRODUCTS'])
elif kind=='javac':
 p=value('-d')/'org/telegram/loom/android/Fake.class';p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'controlled class fixture')
elif kind=='d8': (value('--output')/'classes.dex').write_bytes(b'controlled dex fixture')
elif kind=='aapt2':
 with zipfile.ZipFile(value('-o'),'w') as z:z.writestr('FIXTURE-NOT-AN-APK','controlled aapt2 boundary')
elif kind=='zipalign':shutil.copyfile(args[-2],args[-1])
elif kind=='keytool':value('-keystore').write_bytes(b'fake signing boundary; not a key')
elif kind=='apksigner' and args[0]=='sign':shutil.copyfile(args[-1],value('--out'))
elif kind=='apksigner' and args[0]=='verify':assert Path(args[-1]).is_file() and args[-1].endswith('TelegramAndroid.apk')
elif kind=='sips':subprocess.run([os.environ['TEST_IMAGE_TOOL'],args[2],'-resize',args[1]+'x'+args[1],args[4]],check=True)
elif kind=='sysctl':assert args==['-n','hw.ncpu'];print('7')
elif kind=='uname':print('Darwin' if args==['-s'] else 'arm64')
'''
PACK='''import json,os,sys
from pathlib import Path
args=sys.argv[1:]
with open(os.environ['TEST_LOG'],'a') as f:f.write(json.dumps({'tool':Path(__file__).name,'argv':args,'cwd':os.getcwd(),'env':{k:os.environ.get(k) for k in ('ANDROID_HOME','ANDROID_NDK_HOME','JAVA_HOME','RUSTUP_TOOLCHAIN','LOOM_PORTABLE','TELEGRAM_ENGINE','CLIENT_NATIVE_LIBRARY','LOOM_ANDROID_HOST')}})+'\\n')
def val(flag):return Path(args[args.index(flag)+1])
if args and args[0]=='files':
 val('--folder').mkdir(parents=True,exist_ok=True);val('--archive').write_bytes(b'controlled app archive')
elif args and args[0]=='libraries':
 p=val('--output');p.mkdir(parents=True,exist_ok=True);(p/'libTelegram.so').write_bytes(b'controlled library fixture')
'''

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def png_size(path):
    raw=path.read_bytes()
    if len(raw)<100 or raw[:8]!=b'\x89PNG\r\n\x1a\n' or raw[12:16]!=b'IHDR':raise AssertionError('not a real resized PNG')
    return struct.unpack('>II',raw[16:24])

class HostBuildTests(unittest.TestCase):
    def setUp(self):
        if sys.platform!='linux':self.skipTest('These tests exercise the Linux host and emulate only Darwin command selection')
        self.image=shutil.which('magick') or shutil.which('convert')
        self.assertIsNotNone(self.image,'install ImageMagick for actual Linux icon resizing')
        self.assertTrue(ICON.is_file(),'missing original project icon')
        self.tmp=tempfile.TemporaryDirectory(prefix='telegram-android-host-');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.home=self.root/'home';self.home.mkdir();self.bin=self.root/'tools';self.bin.mkdir()
        self.app=self.root/'app';self.android=self.app/'packages/TelegramHost/Android';self.android.mkdir(parents=True)
        shutil.copyfile(SCRIPT,self.android/'build.sh');(self.android/'res').mkdir();(self.android/'AndroidManifest.xml').write_text('<manifest/>')
        self.loom=self.app/'packages/Loom/Devkit/android';(self.loom/'java/org/telegram/loom/android').mkdir(parents=True);(self.loom/'java/org/telegram/loom/android/LoomHostActivity.java').write_text('class LoomHostActivity {}')
        self.host_lib=self.loom/'target/aarch64-linux-android/release';self.host_lib.mkdir(parents=True);(self.host_lib/'libloomhost.so').write_bytes(b'controlled host library')
        self.products=self.root/'actual products';self.products.mkdir();(self.products/'libTelegram.so').write_bytes(b'controlled swift library')
        self.engine=self.root/'staged engine';(self.engine/'native').mkdir(parents=True)
        self.scratch=self.root/'scratch';self.log=self.root/'calls.jsonl';self.logo=self.app/'Telegram-Mac/Assets.xcassets/AppIcon.appiconset/Logo_512.png';self.logo.parent.mkdir(parents=True);shutil.copyfile(ICON,self.logo)
        self.java=self.root/'selected jdk';(self.java/'bin').mkdir(parents=True)
        self.command(self.java/'bin/javac');(self.bin/'javac').symlink_to(self.java/'bin/javac')
        self.command(self.java/'bin/keytool')
        for tool in ('swift','cargo'):self.command(self.bin/tool)
        (self.app/'skins').mkdir();(self.app/'skins/pack.py').write_text(PACK);(self.android/'pack.py').write_text(PACK)
        self.env={k:v for k,v in os.environ.items() if not k.startswith(('ANDROID_','SWIFT_','TEST_','TELEGRAM_','LOOM_','CARGO_','RUSTUP_')) and k not in ('JAVA_HOME','JOBS','SCRATCH','ENGINE','PRODUCTS','CONFIGURATION','SKIP_SWIFT','SAMPLE_ACCOUNT','XDG_CONFIG_HOME','PYTHON')}
        self.env.update(HOME=str(self.home),PATH=str(self.bin)+os.pathsep+os.environ['PATH'],ENGINE=str(self.engine),SCRATCH=str(self.scratch),CONFIGURATION='release',TEST_LOG=str(self.log),TEST_PRODUCTS=str(self.products),TEST_IMAGE_TOOL=self.image)
        self.sdk=self.home/'Android/Sdk';self.ndk=self.sdk/'ndk/30.0.16248370';self.runtime=self.home/'.swiftpm/swift-sdks'/VERSION
        self.install_sdk(self.sdk,self.ndk,'linux-x86_64');self.install_ndk(self.ndk,'darwin-x86_64')
        self.runtime.mkdir(parents=True);(self.runtime/'libswiftCore.so').write_bytes(b'controlled Swift SDK runtime')
    def command(self,path):
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(SCRIPT_TOOL);path.chmod(0o755)
    def install_ndk(self,ndk,tag):
        root=ndk/'toolchains/llvm/prebuilt'/tag;(root/'sysroot/usr/lib/aarch64-linux-android/28').mkdir(parents=True,exist_ok=True)
        for tool in ('llvm-readelf','llvm-strip'):self.command(root/'bin'/tool)
    def install_sdk(self,sdk,ndk,tag):
        platform=sdk/'platforms/android-36/android.jar';platform.parent.mkdir(parents=True,exist_ok=True);platform.write_bytes(b'controlled SDK platform')
        for name in ('d8','aapt2','zipalign','apksigner'):self.command(sdk/'build-tools/36.0.0'/name)
        self.install_ndk(ndk,tag)
    def run_build(self,**extra):
        e=self.env|{k:str(v) for k,v in extra.items()};self.log.unlink(missing_ok=True)
        done=subprocess.run(['bash',str(self.android/'build.sh')],cwd=self.app,env=e,capture_output=True,text=True,timeout=60)
        calls=[json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []
        return done,calls
    def assert_ok(self,done):self.assertEqual(done.returncode,0,done.stdout+'\n'+done.stderr)
    def tool(self,calls,tool):return [r for r in calls if r['tool']==tool]
    def icons(self):
        self.assertEqual(png_size(self.logo),(512,512));self.assertEqual(sha(self.logo),sha(ICON))
        for density,size in DENSITIES.items():self.assertEqual(png_size(self.scratch/'apk/icons'/('mipmap-'+density)/'icon.png'),(size,size))
    def test_linux_defaults_actual_host_and_icon_resize(self):
        done,calls=self.run_build();self.assert_ok(done);self.icons()
        cargo=self.tool(calls,'cargo');self.assertEqual(len(cargo),2)
        jobs=subprocess.check_output(['getconf','_NPROCESSORS_ONLN'],text=True).strip()
        self.assertEqual(cargo[0]['argv'],['ndk','-t','arm64-v8a','--platform','28','build','--release','--lib','-j',jobs])
        self.assertEqual(cargo[1]['argv'],['ndk','-t','arm64-v8a','--platform','28','build','--release','--locked','-p','loomhost','-j',jobs])
        self.assertEqual(cargo[0]['cwd'],str(self.engine/'native'));self.assertEqual(cargo[1]['cwd'],str(self.loom))
        sw=self.tool(calls,'swift');self.assertEqual(len(sw),2)
        self.assertIn('swift-6.4.4-RELEASE_android',sw[0]['argv']);self.assertIn('aarch64-unknown-linux-android28',sw[0]['argv']);self.assertIn('release',sw[0]['argv']);self.assertEqual(sw[0]['argv'][-2:],['--jobs',jobs]);self.assertNotIn('-DSAMPLE_ACCOUNT',sw[0]['argv']);self.assertEqual(sw[1]['argv'][-1],'--show-bin-path')
        self.assertEqual(sw[0]['env']['ANDROID_HOME'],str(self.sdk));self.assertEqual(sw[0]['env']['ANDROID_NDK_HOME'],str(self.ndk));self.assertEqual(sw[0]['env']['JAVA_HOME'],str(self.java));self.assertEqual(sw[0]['env']['CLIENT_NATIVE_LIBRARY'],str(self.engine/'native/target/aarch64-linux-android/release'))
        libs=next(r for r in self.tool(calls,'pack.py') if r['argv'][0]=='libraries')['argv'];self.assertIn(str(self.ndk/'toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf'),libs);self.assertIn(str(self.runtime),libs);self.assertNotIn(str(self.ndk/'toolchains/llvm/prebuilt/darwin-x86_64/bin/llvm-readelf'),libs)
        self.assertEqual(len(self.tool(calls,'keytool')),1);sign,verify=self.tool(calls,'apksigner');self.assertEqual(sign['argv'][:5],['sign','--ks',str(self.scratch/'debug.jks'),'--ks-pass','pass:android']);self.assertEqual(verify['argv'],['verify',str(self.scratch/'TelegramAndroid.apk')]);self.assertFalse(self.tool(calls,'sips'))
    def test_explicit_overrides_and_pack_only_preserve_existing_key(self):
        sdk=self.root/'SDK override';ndk=self.root/'NDK override';runtime=self.root/'Swift runtime override';runtime.mkdir();(runtime/'libswiftCore.so').write_bytes(b'controlled library')
        self.install_sdk(sdk,ndk,'linux-x86_64');self.scratch.mkdir();key=self.scratch/'debug.jks';key.write_bytes(b'existing controlled key')
        done,calls=self.run_build(ANDROID_HOME=sdk,ANDROID_NDK_HOME=ndk,JAVA_HOME=self.java,SWIFT_RUNTIME=runtime,PRODUCTS=self.products,SKIP_SWIFT=1,JOBS=2);self.assert_ok(done);self.icons()
        self.assertEqual(key.read_bytes(),b'existing controlled key');self.assertFalse(self.tool(calls,'keytool'));self.assertFalse(self.tool(calls,'swift'));self.assertFalse(self.tool(calls,'cargo'))
        libs=next(r for r in self.tool(calls,'pack.py') if r['argv'][0]=='libraries')['argv'];self.assertIn(str(ndk/'toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf'),libs);self.assertIn(str(runtime),libs)
    def test_sdk_root_fallback_and_xdg_runtime(self):
        sdk=self.root/'SDK root';ndk=sdk/'ndk/30.0.16248370';self.install_sdk(sdk,ndk,'linux-x86_64');xdg=self.root/'config';runtime=xdg/'swiftpm/swift-sdks'/VERSION;runtime.mkdir(parents=True);(runtime/'libswiftCore.so').write_bytes(b'controlled library')
        done,calls=self.run_build(ANDROID_SDK_ROOT=sdk,XDG_CONFIG_HOME=xdg,JOBS=3);self.assert_ok(done)
        sw=self.tool(calls,'swift')[0];self.assertEqual(sw['env']['ANDROID_HOME'],str(sdk));self.assertEqual(sw['argv'][-2:],['--jobs','3'])
        libs=next(r for r in self.tool(calls,'pack.py') if r['argv'][0]=='libraries')['argv'];self.assertIn(str(runtime),libs)
    def test_darwin_command_selection_preserves_sips_and_paths(self):
        for tool in ('uname','sysctl','sips'):self.command(self.bin/tool)
        sdk=self.home/'Library/Android/sdk';ndk=sdk/'ndk/30.0.16248370';self.install_sdk(sdk,ndk,'darwin-x86_64');runtime=self.home/'Library/org.swift.swiftpm/swift-sdks'/VERSION;runtime.mkdir(parents=True);(runtime/'libswiftCore.so').write_bytes(b'controlled library')
        done,calls=self.run_build(JAVA_HOME=self.java);self.assert_ok(done);self.icons()
        self.assertEqual(self.tool(calls,'swift')[0]['argv'][-2:],['--jobs','7']);self.assertEqual(self.tool(calls,'swift')[0]['env']['ANDROID_HOME'],str(sdk))
        self.assertEqual([r['argv'][:2] for r in self.tool(calls,'sips')],[['-Z',str(n)] for n in DENSITIES.values()]);libs=next(r for r in self.tool(calls,'pack.py') if r['argv'][0]=='libraries')['argv'];self.assertIn(str(ndk/'toolchains/llvm/prebuilt/darwin-x86_64/bin/llvm-readelf'),libs);self.assertIn(str(runtime),libs)
    def test_missing_native_host_ndk_stops_before_removing_previous_outputs(self):
        shutil.rmtree(self.ndk/'toolchains/llvm/prebuilt/linux-x86_64');apk=self.scratch/'apk';apk.mkdir(parents=True);marker=apk/'previous';marker.write_text('leave me')
        done,calls=self.run_build();self.assertNotEqual(done.returncode,0);self.assertIn('Install Android NDK r30 for linux-x86_64',done.stderr);self.assertEqual(marker.read_text(),'leave me');self.assertFalse(calls)
    def test_missing_runtime_and_invalid_jobs_fail_before_packaging(self):
        apk=self.scratch/'apk';apk.mkdir(parents=True);marker=apk/'previous';marker.write_text('leave me');(self.runtime/'libswiftCore.so').unlink()
        done,calls=self.run_build();self.assertNotEqual(done.returncode,0);self.assertIn('matching Swift',done.stderr);self.assertFalse(calls);self.assertEqual(marker.read_text(),'leave me')
        done,calls=self.run_build(JOBS=0);self.assertNotEqual(done.returncode,0);self.assertIn('JOBS must be a positive integer',done.stderr);self.assertFalse(calls);self.assertEqual(marker.read_text(),'leave me')

if __name__=='__main__':unittest.main(verbosity=2)
