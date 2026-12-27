import argparse, hashlib, json, plistlib
from pathlib import Path

def blob(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()

arg=argparse.ArgumentParser()
arg.add_argument("--repo",type=Path,required=True)
arg.add_argument("--fixture",type=Path,required=True)
opt=arg.parse_args()
root=opt.repo.resolve()
fixture=opt.fixture.resolve()
assert not fixture.exists()
fixture.mkdir(parents=True)
resources=root/"packages/AssistantStudio/Sources/StudioCore/StudioResources"
catalog=json.loads((resources/"starters.json").read_text())
starter=next(x for x in catalog if x["kind"]=="widget")
title="Studio Snapshot QA"
items={}
for identifier,valid in [("assistant.qa-snapshot",True),("assistant.qa-bad",False)]:
    manifest={"format":1,"id":identifier,"name":title,"version":"1.0.0","author":"Dictator","minimumEngineVersion":"1.0.0","documents":{"main":"documents/main.loom"},"permissions":[{"id":x["id"],"required":x["id"] not in ("notifications","drafts.write"),"reason":x["reason"]} for x in starter["permissions"]],"extensions":[{k:v.replace("{{TITLE}}",title) if isinstance(v,str) else v for k,v in entry.items()} for entry in starter["entries"]]}
    files={"plugin.json":json.dumps(manifest,ensure_ascii=False).encode(),"documents/main.loom":(resources/"Starters/widget/main.loom").read_text().replace("{{TITLE}}",title).encode(),"tests/main.test.loom":(resources/"Starters/widget/main.test.loom").read_text().replace("{{TITLE}}",title).encode(),"tests/main.mock.json":json.dumps(starter["mock"],ensure_ascii=False).encode()+b" "*65536}
    data=plistlib.dumps(files,fmt=plistlib.FMT_BINARY)
    assert 32768<len(data)<128*1024
    folder=fixture/identifier
    folder.mkdir()
    (folder/"1.0.0.plist").write_bytes(data if valid else b"x"+data[1:])
    items[identifier]={"id":identifier,"name":title,"versions":[{"version":"1.0.0","date":0,"summary":"Synthetic QA snapshot","grants":[],"digest":None}],"removed":True}
(fixture/"index.json").write_text(json.dumps({"items":items}),encoding="utf-8")
hook=root/"Telegram-Mac/packages-integration/hooks/LoomPluginsInstall.swift"
raw=hook.read_bytes()
assert blob(raw)=="5055c6a01de97567efd9cbe77995827f57059935"
source=raw.decode()
old="            prepare: { root in\n                let studio = try AssistantStudio.prepare(root: studioRoot(root))"
new="""            prepare: { root in
                if let path = ProcessInfo.processInfo.environment["TG_QA_STUDIO_FIXTURE"],
                   let allowed = ProcessInfo.processInfo.environment["TG_QA_STUDIO_ROOT"] {
                    let target = studioRoot(root).appendingPathComponent("history", isDirectory: true)
                    let base = URL(fileURLWithPath: allowed).standardizedFileURL.path
                    guard target.standardizedFileURL.path.hasPrefix(base + "/") else {
                        fatalError("STUDIO_QA_SEED_REFUSED")
                    }
                    if !FileManager.default.fileExists(atPath: target.path) {
                        try FileManager.default.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
                        try FileManager.default.copyItem(at: URL(fileURLWithPath: path), to: target)
                        print("STUDIO_QA_SEEDED")
                    }
                }
                let studio = try AssistantStudio.prepare(root: studioRoot(root))"""
assert source.count(old)==1
source=source.replace(old,new)
old="        self.studio = studio\n        pluginInterface.origin"
new="""        self.studio = studio
        if ProcessInfo.processInfo.environment["TG_QA_STUDIO_FIXTURE"] != nil {
            DispatchQueue.main.asyncAfter(deadline: .now() + 8) { [weak studio] in
                guard let studio else { return }
                let id = "assistant.qa-snapshot"
                studio.call("addon_read", ["id": id, "path": "documents/main.loom"]) { read in
                    let files = read["files"] as? [String: String]
                    let readOK = read["ok"] as? Bool == true && files?["documents/main.loom"]?.contains("Studio Snapshot QA") == true && read["applied_version"] as? String == "1.0.0"
                    print("STUDIO_QA_READ=" + (readOK ? "PASS" : "FAIL") + " " + String(describing: read["error"]))
                    studio.call("addon_read", ["id": "assistant.qa-bad", "path": "documents/main.loom"]) { bad in
                        let rejected = bad["ok"] as? Bool == false && bad["kind"] as? String == "missing"
                        print("STUDIO_QA_CORRUPT=" + (rejected ? "PASS" : "FAIL"))
                        studio.call("addon_preview", ["id": id, "theme": "day", "width": 360, "height": 240]) { day in
                            let dayOK = day["ok"] as? Bool == true && (day["texts"] as? [String])?.contains("Studio Snapshot QA") == true && day["png"] as? String != nil
                            print("STUDIO_QA_DAY=" + (dayOK ? "PASS" : "FAIL") + " " + String(describing: day["error"]))
                            studio.call("addon_preview", ["id": id, "theme": "night", "width": 360, "height": 240]) { night in
                                let nightOK = night["ok"] as? Bool == true && (night["texts"] as? [String])?.contains("Studio Snapshot QA") == true && night["png"] as? String != nil
                                print("STUDIO_QA_NIGHT=" + (nightOK ? "PASS" : "FAIL") + " " + String(describing: night["error"]))
                                print("STUDIO_QA_RESULT=" + (readOK && rejected && dayOK && nightOK ? "PASS" : "FAIL"))
                            }
                        }
                    }
                }
            }
        }
        pluginInterface.origin"""
assert source.count(old)==1
hook.write_text(source.replace(old,new),encoding="utf-8",newline="\n")
print("Prepared exact QA-only app hook and synthetic valid/corrupt snapshot fixtures")
