import Foundation

/// BLAKE2b with a digest of 20 bytes, which is what the NAS knows a file by (extract.file_hash). CryptoKit has none.
/// Written after RFC 7693, without a key.
struct Blake2b {
    static let length = 20
    private static let block = 128
    private static let start: [UInt64] = [0x6a09e667f3bcc908, 0xbb67ae8584caa73b, 0x3c6ef372fe94f82b, 0xa54ff53a5f1d36f1,
                                          0x510e527fade682d1, 0x9b05688c2b3e6c1f, 0x1f83d9abfb41bd6b, 0x5be0cd19137e2179]
    /// In which order each round takes the words of a block. The last two rounds are the first two again.
    private static let order: [UInt8] = [
        0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
        14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3,
        11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4,
        7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8,
        9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13,
        2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9,
        12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11,
        13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10,
        6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5,
        10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0,
        0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
        14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3,
    ]

    private var state = Self.start
    private var count: UInt64 = 0
    /// What hasn't made a whole block yet. The last block is worked differently, so a full one waits until more comes.
    private var rest = [UInt8]()

    init() {
        state[0] ^= 0x01010000 ^ UInt64(Self.length)
        rest.reserveCapacity(Self.block)
    }

    mutating func update(_ data: some DataProtocol) {
        for region in data.regions { region.withUnsafeBytes { take($0) } }
    }

    private mutating func take(_ bytes: UnsafeRawBufferPointer) {
        var bytes = bytes[...]
        if !rest.isEmpty {
            let some = bytes.prefix(Self.block - rest.count)
            rest.append(contentsOf: some)
            bytes = bytes.dropFirst(some.count)
            guard !bytes.isEmpty else { return }
            let whole = rest
            whole.withUnsafeBytes { work($0, adding: Self.block, isLast: false) }
            rest.removeAll(keepingCapacity: true)
        }
        while bytes.count > Self.block {
            work(UnsafeRawBufferPointer(rebasing: bytes.prefix(Self.block)), adding: Self.block, isLast: false)
            bytes = bytes.dropFirst(Self.block)
        }
        rest.append(contentsOf: bytes)
    }

    func finalize() -> String {
        var last = self
        let filled = last.rest + [UInt8](repeating: 0, count: Self.block - last.rest.count)
        filled.withUnsafeBytes { last.work($0, adding: last.rest.count, isLast: true) }
        return (0..<Self.length).map { String(format: "%02x", UInt8(truncatingIfNeeded: last.state[$0 / 8] >> (8 * UInt64($0 % 8)))) }.joined()
    }

    private mutating func work(_ block: UnsafeRawBufferPointer, adding: Int, isLast: Bool) {
        count += UInt64(adding)
        let count = count
        state.withUnsafeMutableBufferPointer { h in
            Self.order.withUnsafeBufferPointer { order in
                withUnsafeTemporaryAllocation(of: UInt64.self, capacity: 32) { all in
                    // The first 16 are what's worked on, the others the block's words
                    let v = all.baseAddress!, m = v + 16
                    for i in 0..<16 { (m + i).initialize(to: UInt64(littleEndian: block.loadUnaligned(fromByteOffset: i * 8, as: UInt64.self))) }
                    for i in 0..<8 {
                        (v + i).initialize(to: h[i])
                        (v + 8 + i).initialize(to: Self.start[i])
                    }
                    v[12] ^= count
                    if isLast { v[14] = ~v[14] }

                    @inline(__always) func mix(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ x: UInt64, _ y: UInt64) {
                        v[a] = v[a] &+ v[b] &+ x
                        v[d] = Self.turned(v[d] ^ v[a], 32)
                        v[c] = v[c] &+ v[d]
                        v[b] = Self.turned(v[b] ^ v[c], 24)
                        v[a] = v[a] &+ v[b] &+ y
                        v[d] = Self.turned(v[d] ^ v[a], 16)
                        v[c] = v[c] &+ v[d]
                        v[b] = Self.turned(v[b] ^ v[c], 63)
                    }
                    var s = order.baseAddress!
                    for _ in 0..<12 {
                        mix(0, 4, 8, 12, m[Int(s[0])], m[Int(s[1])])
                        mix(1, 5, 9, 13, m[Int(s[2])], m[Int(s[3])])
                        mix(2, 6, 10, 14, m[Int(s[4])], m[Int(s[5])])
                        mix(3, 7, 11, 15, m[Int(s[6])], m[Int(s[7])])
                        mix(0, 5, 10, 15, m[Int(s[8])], m[Int(s[9])])
                        mix(1, 6, 11, 12, m[Int(s[10])], m[Int(s[11])])
                        mix(2, 7, 8, 13, m[Int(s[12])], m[Int(s[13])])
                        mix(3, 4, 9, 14, m[Int(s[14])], m[Int(s[15])])
                        s += 16
                    }
                    for i in 0..<8 { h[i] ^= v[i] ^ v[i + 8] }
                }
            }
        }
    }

    @inline(__always) private static func turned(_ x: UInt64, _ by: UInt64) -> UInt64 { (x >> by) | (x << (64 - by)) }
}

/// `extract.file_hash` of the NAS, letter for letter: of the size in digits, and then of the whole file, or of three
/// samples of one that's over 64 MiB.
enum FileHash {
    static let whole: Int64 = 64 << 20
    static let sample = 4 << 20

    /// `read` gives this many bytes from there on, or as many as there are.
    static func of(size: Int64, read: (_ at: Int64, _ count: Int) throws -> Data) throws -> String {
        var hash = Blake2b()
        hash.update(Data(String(size).utf8))
        if size <= whole {
            var at: Int64 = 0
            while at < size {
                // iOS would keep every one of them until this comes back
                let some = try autoreleasepool { try read(at, 1 << 20) }
                guard !some.isEmpty else { throw CocoaError(.fileReadCorruptFile) }
                hash.update(some)
                at += Int64(some.count)
            }
        } else {
            for at in [0, size / 2, size - Int64(sample)] {
                let some = try read(at, sample)
                guard some.count == sample else { throw CocoaError(.fileReadCorruptFile) }
                hash.update(some)
            }
        }
        return hash.finalize()
    }
}
