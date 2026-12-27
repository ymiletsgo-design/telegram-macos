#!/usr/bin/env python3
import argparse, hashlib, json, os, pathlib, shutil, signal, subprocess, time
from pathlib import Path
from verify_full_app import validate_fixture, validate_evidence, sha
def run(args, **kw):
    return subprocess.run([str(x) for x in args], check=True, **kw)
def isolated(env):
    # The hosted runner disallows unprivileged user namespaces. Create only a
    # network namespace via the runner's provisioned sudo, then irrevocably drop
    # root/capabilities before any Telegram process or QA fixture runs.
    allowed = ("HOME", "PATH", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
               "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "LIBGL_ALWAYS_SOFTWARE",
               "DBUS_SESSION_BUS_ADDRESS", "PULSE_SERVER", "TG_QA_UPDATE_STATE_LOG",
               "TG_ISOLATED_PROFILE", "LD_LIBRARY_PATH", "LANG", "LC_ALL")
    assert os.getuid() != 0 and os.getgid() != 0
    prefix = ["sudo", "-n", "/usr/bin/unshare", "-n", "--", "/usr/bin/setpriv",
              "--reuid", str(os.getuid()), "--regid", str(os.getgid()), "--init-groups",
              "--no-new-privs", "--inh-caps=-all", "--ambient-caps=-all", "--bounding-set=-all",
              "/usr/bin/env", "-i"]
    return prefix + [f"{key}={env[key]}" for key in allowed if key in env]
def verify_sandbox(log, outside):
    lines = log.splitlines()
    values = dict(line.split("=", 1) for line in lines if line.startswith("QA_") and "=" in line)
    assert values.get("QA_NETNS") not in (None, outside), values
    assert values.get("QA_UID") == str(os.getuid()) and values.get("QA_GID") == str(os.getgid()), values
    assert values.get("QA_CAPEFF") == "0000000000000000" and values.get("QA_NNP") == "1", values
    assert values.get("QA_ROUTES") == "0" and values.get("QA_LINKS") == "1", values
    return values["QA_NETNS"]
QA_CHECK = r'''printf "QA_NETNS=%s
QA_UID=%s
QA_GID=%s
" "$(readlink /proc/self/ns/net)" "$(id -u)" "$(id -g)"
printf "QA_CAPEFF=%s
QA_NNP=%s
" "$(awk '/^CapEff:/ {print $2}' /proc/self/status)" "$(awk '/^NoNewPrivs:/ {print $2}' /proc/self/status)"
printf "QA_ROUTES=%s
QA_LINKS=%s
" "$(ip route | wc -l)" "$(ip -o link show | wc -l)"
test "$(id -u)" != 0 && test "$(awk '/^CapEff:/ {print $2}' /proc/self/status)" = 0000000000000000 && test "$(awk '/^NoNewPrivs:/ {print $2}' /proc/self/status)" = 1 && test "$(ip route | wc -l)" = 0 && test "$(ip -o link show | wc -l)" = 1 || exit 97
'''
def record(path, value):
    path.write_text(json.dumps(value, indent=2), encoding="utf-8")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--program", required=True, type=Path)
    p.add_argument("--work", required=True, type=Path)
    p.add_argument("--evidence", required=True, type=Path)
    p.add_argument("--base", required=True)
    p.add_argument("--source", choices=["candidate","stock"], required=True)
    p.add_argument("--swift", required=True)
    p.add_argument("--rust", required=True)
    opt=p.parse_args()
    program=opt.program.resolve()
    built=program.parent
    work=opt.work.resolve(); work.mkdir(parents=True,exist_ok=False)
    evidence=opt.evidence.resolve(); evidence.mkdir(parents=True,exist_ok=False)
    assert program.name=="Telegram" and program.is_file() and (built/"Info.plist").is_file()
    assert os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY")
    outside=os.readlink("/proc/self/ns/net")
    probe=run(isolated(os.environ)+["/bin/sh","-c",QA_CHECK],capture_output=True,text=True).stdout
    verify_sandbox(probe,outside)
    print("Network namespace verified:",probe,flush=True)
    fixtures=work/"fixtures"
    run(["python3",Path(__file__).with_name("make-safe-feeds.py"),"--out",fixtures,"--base-plist",built/"Info.plist","--system","linux-x64"])
    rows=validate_fixture(fixtures/"expectations.json",fixtures)
    manifest={"commit":opt.base,"app":"TelegramHost","source":opt.source,"offline":True,"system":os.uname().sysname+" "+os.uname().machine,"swift":opt.swift,"rust":opt.rust,"programSHA256":sha(program)}
    record(evidence/"manifest.json",manifest)
    (evidence/"namespace-probe.txt").write_text(probe)
    for row in rows:
        case=row["case"];result=evidence/case;result.mkdir()
        scratch=work/case;scratch.mkdir();app=scratch/"app";app.mkdir()
        # Copy the actual executable; share only immutable build-time resource paths.
        exe=app/"Telegram";shutil.copy2(program,exe)
        for src in built.iterdir():
            if src.name in {"Telegram","Info.plist",".telegram-update"}:continue
            (app/src.name).symlink_to(src,target_is_directory=src.is_dir())
        plist=app/"Info.plist";shutil.copy2(row["plist"],plist)
        profile=scratch/"data";profile.mkdir()
        env=dict(os.environ)
        for key in ["XDG_DATA_HOME","XDG_CONFIG_HOME","XDG_CACHE_HOME"]:
            target=scratch/key;target.mkdir();env[key]=str(target)
        env["TG_QA_UPDATE_STATE_LOG"]=str(result/"states.jsonl")
        env["TG_ISOLATED_PROFILE"]="update-feed-qa-"+case
        env["HOME"]=str(scratch/"home");Path(env["HOME"]).mkdir()
        env["LD_LIBRARY_PATH"]=str(built)+(":"+env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        env.pop("LD_PRELOAD",None)
        before=sha(exe);plist_before=sha(plist)
        assert before==manifest["programSHA256"]
        args=isolated(env)+["/bin/sh","-c",QA_CHECK+'\nexec "$@"',"qa",str(exe),"--root",str(profile),"--open","settings.appupdate","--size","1200x760"]
        terminal=False;exit_label=None
        with (result/"runtime.log").open("wb") as stream:
            proc=subprocess.Popen(args,cwd=app,env=env,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
            try:
                end=time.monotonic()+(100 if case=="signed-near-cap" else 60)
                while time.monotonic()<end:
                    if proc.poll() is not None:break
                    try:
                        states=[json.loads(l) for l in (result/"states.jsonl").read_text().splitlines() if l.strip()]
                    except (FileNotFoundError,json.JSONDecodeError):states=[]
                    if states and states[-1].get("status") in {"uptodate","failed","ready","installing"}:
                        terminal=True
                        break
                    time.sleep(.2)
                if terminal:
                    time.sleep(2)
                    run(["import","-window","root","-format","png",result/"window.png"])
                    assert (result/"window.png").stat().st_size>1000
                    colors=int(run(["identify","-format","%k",result/"window.png"],capture_output=True,text=True).stdout)
                    assert colors>=16, f"{case}: blank screenshot"
                exit_label="normal" if proc.poll()==0 else "terminated-after-terminal" if terminal and proc.poll() is None else "failed"
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid,signal.SIGTERM)
                    try:proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid,signal.SIGKILL);proc.wait()
        log=(result/"runtime.log").read_text(errors="replace")
        actual_ns=verify_sandbox(log,outside)
        assert terminal and exit_label in {"normal","terminated-after-terminal"}, f"{case}: no normal terminal state; {log[-1500:]}"
        artifacts=[]
        for path in [app/".telegram-update",profile/".telegram-update"]:
            if path.exists():artifacts.extend(p.name for p in path.iterdir())
        record(result/"record.json",{"programBefore":before,"programAfter":sha(exe),"plistBefore":plist_before,"plistAfter":sha(plist),"fixtureSHA256":sha(row["feed"]),"exit":exit_label,"rootIsolated":True,"updateArtifacts":artifacts,"networkNamespace":actual_ns,"exitCode":proc.returncode})
        print(case, "terminal",exit_label,"isolated",actual_ns,flush=True)
        assert sha(exe)==before and sha(plist)==plist_before
        # The runner-created copy is disposable; retain screenshots, hashes, states and logs.
        shutil.rmtree(scratch)
    validate_evidence(rows,evidence)
if __name__=="__main__":main()
