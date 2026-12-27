import Foundation

@inline(never) func consume(_ data: Data, _ ranges: [Range<Int>], _ method: Int) -> Int {
    var values: [Data] = []
    values.reserveCapacity(ranges.count)
    for range in ranges {
        switch method {
        case 0: values.append(Data(data[range]))
        case 1: values.append(data.subdata(in: range))
        default:
            var bytes = Data()
            bytes.reserveCapacity(range.count)
            bytes.append(contentsOf: data[range])
            values.append(bytes)
        }
    }
    return values.reduce(0) { sum, bytes in
        precondition(bytes.startIndex == 0)
        return sum &+ bytes.count &+ Int(bytes.first ?? 0) &+ Int(bytes.last ?? 0)
    }
}

func summary(_ v: [UInt64]) -> [UInt64] {
    let a = v.sorted()
    return [a[a.count / 2], a[a.count * 95 / 100], a[0], a.last!]
}

for (count, size) in [(1, 128*1024),(1,512*1024),(1,4*1024*1024),(8,40*1024),(40,360*1024),(4,4*1024*1024),(192,8192)] {
    let n = count * size
    let data = Data(repeating: 49, count: n + 3).dropFirst(3)
    let ranges = (0..<count).map { i in data.startIndex+i*size..<data.startIndex+(i+1)*size }
    for i in [0, count-1] {
        let old = Data(data[ranges[i]])
        let sub = data.subdata(in: ranges[i])
        var appended = Data(); appended.reserveCapacity(size); appended.append(contentsOf: data[ranges[i]])
        precondition(old == sub && sub == appended)
        precondition(old.startIndex == 0 && sub.startIndex == 0 && appended.startIndex == 0)
    }
    for round in 0..<3 {
        var times:[[UInt64]] = [[],[],[]]
        let expected = consume(data,ranges,0)
        for i in 0..<157 {
            for j in 0..<3 {
                let mode=(i+j+round)%3, t=DispatchTime.now().uptimeNanoseconds
                precondition(consume(data,ranges,mode)==expected)
                let elapsed=DispatchTime.now().uptimeNanoseconds-t
                if i>=6 { times[mode].append(elapsed) }
            }
        }
        print("files",count,"bytes",n,"round",round,"old/subdata/append",times.map(summary))
    }
}
