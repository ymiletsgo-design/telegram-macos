#!/usr/bin/env python3
"""Exercise the actual sample-account Telegram through AT-SPI and a private audio sink."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, Gio, GLib


def run(cmd, **kwargs):
    return subprocess.run([str(x) for x in cmd], check=True, **kwargs)


def capture(cmd):
    return run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout


def wait(find, label, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            item = find()
            if item is not None and item is not False:
                return item
        except GLib.Error:
            pass
        while GLib.MainContext.default().iteration(False):
            pass
        time.sleep(.15)
    raise RuntimeError(f'timed out: {label}')


def stop(proc):
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)


def walk(node, ancestors=(), limit=20000):
    stack = [(node, ancestors)]
    for _ in range(limit):
        if not stack:
            return
        n, parents = stack.pop()
        yield n, parents
        for i in reversed(range(n.get_child_count())):
            child = n.get_child_at_index(i)
            if child:
                stack.append((child, parents + (n,)))
    raise RuntimeError('accessibility tree exceeds bounded traversal')


def name(node):
    return node.get_name() or ''


def action_names(node):
    action = node.get_action_iface()
    return [action.get_action_name(i) for i in range(action.get_n_actions())] if action else []


def snapshot(nodes, path):
    rows = [{'role': n.get_role_name(), 'name': name(n), 'description': n.get_description() or '',
             'actions': action_names(n), 'ancestors': [name(x) for x in parents]} for n, parents in nodes]
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False))


def screenshot(path):
    run(['import', '-window', 'root', '-format', 'png', path]); assert path.stat().st_size > 1000
    assert int(capture(['identify', '-format', '%k', path])) >= 16


def playing_control(rows):
    # Never click an unscoped Play button. The fixture caption must be present in
    # the actual tree, and the uniquely identified message control must expose an action.
    captions = [(n, parents) for n, parents in rows if 'A short clip' in (name(n), n.get_description() or '')]
    if len(captions) != 1:
        return None
    n, parents = captions[0]
    suitable = {'play', 'play video', 'watch video', 'open video', 'video', 'a short clip'}
    for scope in (n, *reversed(parents)):
        if scope.get_role_name() in {'application', 'frame', 'window'}:
            break
        found = [(x, an) for x, _ in walk(scope) for an in [action_names(x)] if an and name(x).strip().lower() in suitable and x.get_role_name() in {'push button','toggle button','link','image','panel','list item','section'}]
        if len(found) == 1:
            return found[0][0]
        if len(found) > 1:
            raise RuntimeError('multiple matching actions in the fixture message; no click')
    return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--program', type=Path, required=True)
    p.add_argument('--fixtures', type=Path, required=True)
    p.add_argument('--evidence', type=Path, required=True)
    p.add_argument('--profile', type=Path, required=True)
    args = p.parse_args()
    app = args.program.resolve(); fixtures = args.fixtures.resolve(); evidence = args.evidence.resolve(); profile = args.profile.resolve()
    evidence.mkdir(parents=True, exist_ok=False); profile.mkdir(parents=True, exist_ok=False)
    assert app.is_file() and (fixtures/'video.mp4').is_file() and (fixtures/'audio.m4a').is_file()
    assert os.getuid() != 0 and os.getgid() != 0
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    bus.call_sync('org.a11y.Bus','/org/a11y/bus','org.freedesktop.DBus.Properties','Set',GLib.Variant('(ssv)',('org.a11y.Status','IsEnabled',GLib.Variant('b',True))),None,0,-1,None)
    Atspi.init()
    env = dict(os.environ)
    env['HOME'] = str(profile/'home'); Path(env['HOME']).mkdir()
    for k in ('XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_CONFIG_HOME'):
        env[k] = str(profile/k); Path(env[k]).mkdir()
    env['LD_LIBRARY_PATH'] = str(app.parent) + ':' + env.get('LD_LIBRARY_PATH','')
    env['PULSE_SINK'] = 'soundqa'
    env.pop('LD_PRELOAD',None)
    keys = ('HOME','PATH','DISPLAY','XDG_RUNTIME_DIR','WAYLAND_DISPLAY','XDG_SESSION_TYPE','LIBGL_ALWAYS_SOFTWARE','DBUS_SESSION_BUS_ADDRESS','PULSE_SERVER','PULSE_SINK','XDG_DATA_HOME','XDG_CACHE_HOME','XDG_CONFIG_HOME','LD_LIBRARY_PATH','LANG','LC_ALL')
    cmd = ['sudo','-n','/usr/bin/unshare','-n','--','/usr/bin/setpriv','--reuid',str(os.getuid()),'--regid',str(os.getgid()),'--init-groups','--no-new-privs','--inh-caps=-all','--ambient-caps=-all','--bounding-set=-all','/usr/bin/env','-i'] + [f'{k}={env[k]}' for k in keys if k in env]
    checks = r'''set -eu
printf 'QA_PID=%s\nQA_NETNS=%s\nQA_UID=%s\nQA_GID=%s\n' "$$" "$(readlink /proc/self/ns/net)" "$(id -u)" "$(id -g)"
printf 'QA_CAPEFF=%s\nQA_NNP=%s\nQA_ROUTES=%s\nQA_LINKS=%s\n' "$(awk '/^CapEff:/{print $2}' /proc/self/status)" "$(awk '/^NoNewPrivs:/{print $2}' /proc/self/status)" "$(ip route | wc -l)" "$(ip -o link show | wc -l)"
test "$(id -u)" != 0 && test "$(awk '/^CapEff:/{print $2}' /proc/self/status)" = 0000000000000000 && test "$(awk '/^NoNewPrivs:/{print $2}' /proc/self/status)" = 1 && test "$(ip route | wc -l)" = 0 && test "$(ip -o link show | wc -l)" = 1 || exit 97
exec "$@"'''
    assert capture(['pactl','get-default-sink']).strip() == 'soundqa'
    app_log = evidence/'app.log'
    def capture_pcm(label, duration, trigger=None):
        pcm = evidence/(label+'.pcm')
        with pcm.open('wb') as out, (evidence/(label+'.pulse.log')).open('wb') as err:
            rec = subprocess.Popen(['parec','--raw','--device=soundqa.monitor','--format=s16le','--rate=48000','--channels=1'], stdout=out, stderr=err, start_new_session=True)
            try:
                time.sleep(.35); assert rec.poll() is None
                if trigger:
                    trigger()
                    time.sleep(.6)
                    (evidence/(label+'.sink-inputs.txt')).write_text(capture(['pactl','list','sink-inputs']))
                    time.sleep(max(0,duration-.6))
                else:
                    time.sleep(duration)
            finally:
                stop(rec)
        assert pcm.stat().st_size > 96000
        return pcm
    def verify_pcm(pcm, mode):
        result = capture(['/usr/bin/python3', Path(__file__).with_name('verify-pcm.py'), pcm, '--mode', mode])
        (evidence/(pcm.stem+'.verified.txt')).write_text(result)
        print(pcm.stem,result,flush=True)
    with app_log.open('wb') as log:
        proc = subprocess.Popen(cmd+['/bin/sh','-c',checks,'qa',str(app),'--sample',str(fixtures),'--root',str(profile/'account'),'--open','chat.screen','--peer','7770002','--size','1200x760','--night'],cwd=app.parent,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            def identity():
                values = dict(l.split('=',1) for l in app_log.read_text(errors='replace').splitlines() if l.startswith('QA_') and '=' in l)
                if 'QA_LINKS' not in values:
                    assert proc.poll() is None
                    return None
                assert values['QA_NETNS'] != os.readlink('/proc/self/ns/net')
                assert values['QA_UID']==str(os.getuid()) and values['QA_GID']==str(os.getgid())
                assert values['QA_CAPEFF']=='0000000000000000' and values['QA_NNP']=='1' and values['QA_ROUTES']=='0' and values['QA_LINKS']=='1'
                return int(values['QA_PID'])
            pid=wait(identity,'app sandbox identity')
            def current_tree():
                root = Atspi.get_desktop(0)
                for i in range(root.get_child_count()):
                    child = root.get_child_at_index(i)
                    if child and child.get_process_id() == pid:
                        child.clear_cache()
                        return list(walk(child))
                return None
            rows=wait(current_tree,'actual Telegram accessibility tree',60)
            snapshot(rows,evidence/'initial-tree.json')
            rows=wait(lambda: (r if r and any('A short clip' in (name(n),n.get_description() or '') for n,_ in r) else None) if (r:=current_tree()) else None,'sample video caption',40)
            snapshot(rows,evidence/'before-tree.json'); screenshot(evidence/'before.png')
            button=playing_control(rows)
            assert button is not None,'No uniquely identified accessible play control in sample video message'
            verify_pcm(capture_pcm('before',1.5),'quiet')
            def press():
                current=playing_control(current_tree() or []); assert current is not None
                (evidence/'action.json').write_text(json.dumps({'pid':pid,'role':current.get_role_name(),'name':name(current),'actions':action_names(current)}))
                assert current.get_action_iface().do_action(0),'AT-SPI rejected play action'
            pcm=capture_pcm('play',4.5,press)
            verify_pcm(pcm,'playing'); assert (evidence/'play.sink-inputs.txt').read_text().strip(), 'no active PulseAudio sink input from isolated scenario'; screenshot(evidence/'after-play.png')
            snapshot(current_tree() or [],evidence/'after-tree.json')
            time.sleep(1)
            verify_pcm(capture_pcm('after',1.5),'quiet')
            assert proc.poll() is None
            assert 'SOUND_QA_RENDER bytes=' in app_log.read_text(errors='replace'),'no render observer on PortableSoundQueue'
            (evidence/'result.json').write_text(json.dumps({'app_pid':pid,'app_sha256':hashlib.sha256(app.read_bytes()).hexdigest(),'video_sha256':hashlib.sha256((fixtures/'video.mp4').read_bytes()).hexdigest(),'result':'pass: actual scoped accessible playback and expected tone through real sink, quiet before and after, active PortableSoundQueue render'}))
        finally:
            if proc.poll() is None:
                try:
                    snapshot(current_tree() or [],evidence/'final-tree.json'); screenshot(evidence/'final.png')
                except Exception as error:
                    print('final evidence unavailable:',error,flush=True)
            stop(proc)


if __name__ == '__main__':
    main()
