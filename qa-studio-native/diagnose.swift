import Foundation

let input = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
let style = CommandLine.arguments[2]
let round = Int(CommandLine.arguments[3])!
func checked(_ rust: Bool, _ copy: inout UInt64) -> [String: Data]? {
    rust ? StudioSnapshot.decode(input, copyTime: &copy) : StudioReference.decode(input, copyTime: &copy)
}
var throwaway: UInt64 = 0
let expected = checked(false, &throwaway)!
precondition(checked(true, &throwaway) == expected)
@inline(never) func sample(_ rust: Bool) -> (UInt64, UInt64) {
    var copy: UInt64 = 0
    let start = DispatchTime.now().uptimeNanoseconds
    let value = checked(rust, &copy)!
    let total = DispatchTime.now().uptimeNanoseconds - start
    precondition(value.count == expected.count)
    for (key, bytes) in value {
        let old = expected[key]!
        precondition(bytes.startIndex == 0 && bytes.count == old.count && bytes.first == old.first && bytes.last == old.last)
    }
    return (total, copy)
}
for i in 0..<30 {
    _ = sample((i + round) % 2 == 0)
}
var records: [(Bool, UInt64, UInt64)] = []
records.reserveCapacity(600)
for i in 0..<600 {
    let rust = style == "paired" ? (i + round) % 2 == 0 : style == "swift-block" ? i >= 300 : i < 300
    let (total, copy) = sample(rust)
    records.append((rust,total,copy))
}
for (rust,total,copy) in records {
    print("\(rust ? 1 : 0),\(total),\(copy)")
}
