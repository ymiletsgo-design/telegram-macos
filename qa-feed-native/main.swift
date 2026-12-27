import Foundation
#if os(Linux)
import Glibc
#elseif canImport(Darwin)
import Darwin
#endif

struct ParsedItem: Encodable {
    let build: String, version: String, system: String, url: String, length: Int64, signature: String
    let isCritical: Bool, notes: String, minimumSystem: String

    init(_ item: UpdateItem) {
        (build, version, system, url, length, signature) = (
            item.build, item.version, item.system, item.url.absoluteString, item.length, item.signature.base64EncodedString()
        )
        (isCritical, notes, minimumSystem) = (item.isCritical, item.notes, item.minimumSystem)
    }
}

struct Verdict: Encodable {
    let accepted: Bool
    let items: [ParsedItem]?
}

func oracle(_ input: Data) throws {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    let output = FileHandle.standardOutput
    var buffer = Data()
    var offset = input.startIndex
    while offset < input.endIndex {
        precondition(input.endIndex - offset >= 4, "incomplete record header")
        var count = 0
        for byte in 0..<4 { count |= Int(input[offset + byte]) << (8 * byte) }
        offset += 4
        precondition(input.endIndex - offset >= count, "incomplete record data")
        let feed = Data(input[offset..<(offset + count)])
        offset += count
        let parsed = UpdateFeedReader(feed)
        buffer.append(try encoder.encode(Verdict(accepted: parsed != nil, items: parsed?.items.map(ParsedItem.init))))
        buffer.append(0x0A)
        if buffer.count >= 65536 {
            try output.write(contentsOf: buffer)
            buffer.removeAll(keepingCapacity: true)
        }
    }
    try output.write(contentsOf: buffer)
}

func highWaterKiB() -> Int {
    #if os(Linux) || canImport(Darwin)
    var usage = rusage()
    guard getrusage(0, &usage) == 0 else { return -1 }
    #if os(Linux)
    return Int(usage.ru_maxrss)
    #else
    return Int(usage.ru_maxrss) / 1024
    #endif
    #else
    return -1
    #endif
}

@inline(never)
func fingerprint(_ items: [UpdateItem]?) -> UInt64 {
    guard let items else { return 11 }
    return items.reduce(UInt64(items.count + 13)) {
        $0 &* 131 &+ UInt64($1.build.utf8.count + $1.notes.utf8.count) &+ UInt64($1.length)
    }
}

func bench(_ input: Data, label: String, count: Int, expected: Int) {
    let inputKiB = highWaterKiB()
    let first = UpdateFeedReader(input)?.items
    precondition((first?.count ?? -1) == expected, "baseline fixture has unexpected acceptance")
    var samples = [UInt64]()
    var checksum: UInt64 = 0
    for _ in 0..<7 {
        let start = DispatchTime.now().uptimeNanoseconds
        for _ in 0..<count {
            checksum &+= fingerprint(UpdateFeedReader(input)?.items)
        }
        samples.append((DispatchTime.now().uptimeNanoseconds - start) / UInt64(count))
    }
    samples.sort()
    print("\(label)\t\(input.count)\t\(expected)\t\(samples[3])\t\(samples[0])\t\(samples[6])\t\(inputKiB)\t\(highWaterKiB())\t\(checksum)")
}

let args = CommandLine.arguments
precondition(args.count >= 3, "use oracle FILE or bench FILE LABEL LOOPS EXPECTED_ITEMS")
let input = try Data(contentsOf: URL(fileURLWithPath: args[2]))
if args[1] == "oracle" {
    try oracle(input)
} else {
    precondition(args[1] == "bench" && args.count == 6)
    bench(input, label: args[3], count: Int(args[4])!, expected: Int(args[5])!)
}
