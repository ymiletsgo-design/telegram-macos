import Foundation
import PlatformServices
import TelegramRust

package enum StudioSnapshot {
    package static let maximumBytes = DraftStore.maxTotalBytes + (64 << 10)

    package static func checkFolder(_ url: URL) throws {
        do {
            _ = try Platform.current.regularFiles.openFolder(url.path)
        } catch let error as POSIXError where error.code == .ENOENT {
            return
        } catch {
            throw StudioError.denied("Invalid studio storage folder")
        }
    }

    package static func readRegularBytes(_ url: URL, minimum: Int = 0, maximum: Int) throws -> Data? {
        let file: PlatformOpenFile
        do {
            file = try Platform.current.regularFiles.openFile(url.path)
        } catch let error as POSIXError where error.code == .ENOENT {
            return nil
        } catch {
            throw StudioError.denied("Invalid studio storage file")
        }
        guard file.kind == .file, (minimum...maximum).contains(file.size) else {
            throw StudioError.denied("Invalid studio storage file")
        }
        let data = try file.read(upTo: maximum + 1)
        guard data.count == file.size else { throw StudioError.denied("Studio storage file changed while reading") }
        return data
    }

    package static func write(_ files: [String: Data], to url: URL) throws {
        let encoder = PropertyListEncoder()
        encoder.outputFormat = .binary
        try DraftStore.writeAtomically(try encoder.encode(files), to: url)
    }

    package static func writeJSON<T: Encodable>(_ value: T, to url: URL, limit: Int? = nil) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let data = try encoder.encode(value)
        if let limit, data.count > limit { throw StudioError.budget("Studio index exceeds its size limit") }
        try DraftStore.writeAtomically(data, to: url)
    }

    package static func read(_ url: URL) -> [String: Data]? {
        guard let bytes = (try? readRegularBytes(url, maximum: maximumBytes)) ?? nil else { return nil }
        return decode(bytes)
    }

    package static func decode(_ bytes: Data) -> [String: Data]? {
        let count = bytes.count
        guard (41...maximumBytes).contains(count) else { return nil }
        let base = bytes.startIndex
        var result = [UInt32](repeating: 0, count: 2 + (DraftStore.maxFiles * 2 + 1) * 2)
        if count <= (32 << 10) {
            let input = Array(bytes)
            guard telegram_studio_snapshot_plan(0, input, count, &result, result.count * 4) == TELEGRAM_RUST_DONE else { return nil }
        } else {
            let tailCount = 32 + (DraftStore.maxFiles * 2 + 1) * 8
            var packet: [UInt8] = []
            packet.reserveCapacity(8 + tailCount + 2048)
            packet.append(contentsOf: bytes.prefix(8))
            packet.append(contentsOf: bytes.suffix(tailCount))
            guard telegram_studio_snapshot_meta(UInt64(count), packet, packet.count, &result, result.count * 4) == TELEGRAM_RUST_DONE,
                  result[0] <= DraftStore.maxFiles * 2 + 1, result[1] < result[0] else { return nil }
            let objects = Int(result[0]), root = Int(result[1])
            packet.reserveCapacity(packet.count + objects * 24)
            for i in 0..<objects {
                let offset = Int(result[2 + i * 2]), length = Int(result[3 + i * 2])
                guard offset < count, length > 0, length <= count - offset else { return nil }
                let prefix = i == root ? 10 + DraftStore.maxFiles * 16 : bytes[base + offset] >> 4 == 5 ? 210 : 10
                packet.append(contentsOf: bytes[base + offset..<base + offset + min(length, prefix)])
            }
            guard telegram_studio_snapshot_ranges(UInt64(count), packet, packet.count, &result, result.count * 4) == TELEGRAM_RUST_DONE else { return nil }
        }
        guard result[0] <= DraftStore.maxFiles else { return nil }
        var files: [String: Data] = [:]
        files.reserveCapacity(Int(result[0]))
        for i in 0..<Int(result[0]) {
            let at = 1 + i * 4
            let nameStart = Int(result[at]), nameLength = Int(result[at + 1])
            let dataStart = Int(result[at + 2]), dataLength = Int(result[at + 3])
            guard nameStart <= count, nameLength <= count - nameStart,
                  dataStart <= count, dataLength <= count - dataStart,
                  let path = String(data: bytes[base + nameStart..<base + nameStart + nameLength], encoding: .ascii) else { return nil }
            files[path] = Data(bytes[base + dataStart..<base + dataStart + dataLength])
        }
        return files
    }
}
