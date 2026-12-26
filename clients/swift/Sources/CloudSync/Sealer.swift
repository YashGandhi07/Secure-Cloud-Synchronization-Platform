import CryptoKit
import Foundation

/// Encrypts on the device with a key the server never receives. Each box is bound to its item, so the server can't pass
/// one item off as another. It could still withhold changes or return an older version; that is a documented limit.
public struct Sealer: Sendable {
    private let key: SymmetricKey

    public init(key: SymmetricKey) { self.key = key }

    /// A new random key and the code that carries it to another device. The person must keep the code: without it, or a
    /// device that still has the key, the cloud copy can't be read by anyone.
    public static func newRecoveryCode() -> String {
        let raw = SymmetricKey(size: .bits256).withUnsafeBytes { Data($0) }
        let check = Data(SHA256.hash(data: raw).prefix(2))
        let hex = (raw + check).map { String(format: "%02X", $0) }.joined()
        return stride(from: 0, to: hex.count, by: 4).map { i in
            String(hex[hex.index(hex.startIndex, offsetBy: i)..<hex.index(hex.startIndex, offsetBy: min(i + 4, hex.count))])
        }.joined(separator: "-")
    }

    /// Nil when the code was mistyped.
    public init?(recoveryCode: String) {
        let hex = Array(recoveryCode.uppercased().filter { $0.isHexDigit })
        guard hex.count == 68, recoveryCode.allSatisfy({ $0.isHexDigit || $0 == "-" || $0.isWhitespace }) else { return nil }
        let bytes = Data(stride(from: 0, to: 68, by: 2).compactMap { UInt8(String(hex[$0...$0 + 1]), radix: 16) })
        guard bytes.count == 34, Data(SHA256.hash(data: bytes.prefix(32)).prefix(2)) == bytes.suffix(2) else { return nil }
        self.init(key: SymmetricKey(data: bytes.prefix(32)))
    }

    func seal(_ plain: Data, for context: String) throws -> Data {
        try AES.GCM.seal(plain, using: key, authenticating: Data(context.utf8)).combined!
    }

    func open(_ box: Data, for context: String) throws -> Data {
        try AES.GCM.open(AES.GCM.SealedBox(combined: box), using: key, authenticating: Data(context.utf8))
    }

    /// Item names can be private too, so the server gets an id derived from the name with the key.
    func itemID(_ name: String) -> UUID {
        let h = Array(HMAC<SHA256>.authenticationCode(for: Data("item/\(name)".utf8), using: key))
        return UUID(uuid: (h[0], h[1], h[2], h[3], h[4], h[5], h[6] & 0x0F | 0x80, h[7], h[8] & 0x3F | 0x80, h[9], h[10], h[11], h[12], h[13], h[14], h[15]))
    }
}
