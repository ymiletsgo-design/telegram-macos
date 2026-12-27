import Foundation

let mode = CommandLine.arguments[1]
let useRust = CommandLine.arguments[2] == "rust"
func read(_ bytes: Data, _ rust: Bool) -> [String: Data]? {
    rust ? StudioSnapshot.decode(bytes) : StudioReference.decode(bytes)
}
func word(_ n: Int, into bytes: inout Data) {
    for s in 0..<4 { bytes.append(UInt8(truncatingIfNeeded: n >> (s * 8))) }
}
func encode(_ values: [String: Data]?, into output: inout Data) {
    guard let values else { word(0xffffffff, into: &output); return }
    word(values.count, into: &output)
    for (name, data) in values.sorted(by: { $0.key.utf8.lexicographicallyPrecedes($1.key.utf8) }) {
        precondition(data.startIndex == 0)
        let encoded = Data(name.utf8)
        word(encoded.count, into: &output); output += encoded
        word(data.count, into: &output); output += data
    }
}
@inline(never) func consume(_ input: Data, _ rust: Bool) -> Int {
    guard let result = read(input, rust) else { fatalError("fixture refused") }
    var n = result.count
    for (key, bytes) in result {
        precondition(bytes.startIndex == 0)
        n &+= key.utf8.count &+ bytes.count &+ Int(bytes.first ?? 0) &+ Int(bytes.last ?? 0)
    }
    return n
}
if mode == "oracle" || mode == "write" {
    let input = FileHandle.standardInput.readDataToEndOfFile()
    var cursor = 0, cases = 0
    var output = Data()
    while cursor < input.count {
        let n = (0..<4).reduce(0) { $0 | Int(input[cursor+$1]) << (8*$1) }
        cursor += 4
        let bytes = input.subdata(in: cursor..<cursor+n)
        cursor += n
        let checked = cases % 11 == 0 ? (Data([1, 2, 3]) + bytes).dropFirst(3) : bytes
        cases += 1
        let values = read(checked, useRust)
        if mode == "oracle" { encode(values, into: &output) }
        else if let values {
            let encoder = PropertyListEncoder()
            encoder.outputFormat = .binary
            let written = try encoder.encode(values)
            word(written.count, into: &output); output += written
        }
    }
    FileHandle.standardOutput.write(output)
} else {
    let bytes = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[3]))
    let n = Int(CommandLine.arguments[4])!
    if mode == "single" {
        var times: [UInt64] = []
        for _ in 0..<n {
            let start = DispatchTime.now().uptimeNanoseconds
            _ = consume(bytes, useRust)
            times.append(DispatchTime.now().uptimeNanoseconds - start)
        }
        print(times.map(String.init).joined(separator: ","))
#if os(Linux)
        let status = try String(contentsOfFile: "/proc/self/status", encoding: .utf8)
        let fields = status.split(separator: "\n").first { $0.hasPrefix("VmHWM:") }!.split(whereSeparator: \.isWhitespace)
        print("peak_rss_bytes=\(Int(fields[1])! * 1024)")
#endif
    } else {
        // Check full value including nonzero input offset before timing.
        let original = StudioReference.decode(bytes)
        precondition(StudioSnapshot.decode(bytes) == original)
        precondition(StudioSnapshot.decode((Data([1,2,3]) + bytes).dropFirst(3)) == original)
        let check = consume(bytes, false)
        precondition(consume(bytes, true) == check)
        var a: [UInt64] = [], b: [UInt64] = []
        for i in 0..<(n+6) {
            for rust in i%2 == 0 ? [false,true] : [true,false] {
                let t = DispatchTime.now().uptimeNanoseconds
                precondition(consume(bytes,rust) == check)
                let elapsed = DispatchTime.now().uptimeNanoseconds-t
                if i>=6 { if rust { b.append(elapsed) } else { a.append(elapsed) } }
            }
        }
        print(a.map(String.init).joined(separator: ","))
        print(b.map(String.init).joined(separator: ","))
    }
}
