import CryptoKit
import Foundation
import Testing
@testable import CloudSync

final class MemoryTokens: TokenStore, @unchecked Sendable {
    private let lock = NSLock()
    private var token: String?
    func read() -> String? { lock.withLock { token } }
    func write(_ t: String?) { lock.withLock { token = t } }
}

func temporary() -> URL { FileManager.default.temporaryDirectory.appending(path: "cloudsync-\(UUID()).json") }

@Test func recoveryCodeCarriesTheKeyAndCatchesTypos() throws {
    let code = Sealer.newRecoveryCode()
    let box = try #require(Sealer(recoveryCode: code)).seal(Data("x".utf8), for: "a")
    #expect(try #require(Sealer(recoveryCode: " " + code.lowercased())).open(box, for: "a") == Data("x".utf8))
    let typo = (code.first == "A" ? "B" : "A") + code.dropFirst()
    #expect(Sealer(recoveryCode: typo) == nil && Sealer(recoveryCode: "") == nil)
    #expect(throws: (any Error).self) { try Sealer(recoveryCode: code)!.open(box, for: "b") }
    #expect(throws: (any Error).self) { try Sealer(recoveryCode: Sealer.newRecoveryCode())!.open(box, for: "a") }
}

@Test func nothingIsSentWithoutConsent() async throws {
    let cloud = try CloudSync(url: URL(string: "http://127.0.0.1:9")!, app: "lyra", file: temporary(), sealer: Sealer(key: .init(size: .bits256)), tokens: MemoryTokens())
    try await cloud.set("a", Data("1".utf8))
    await #expect(throws: CloudError.consentNeeded) { try await cloud.sync() }
    #expect(await cloud.value("a") == Data("1".utf8))
}

@Test func plainHTTPIsRefused() {
    #expect(throws: CloudError.self) { try CloudSync(url: URL(string: "http://example.org")!, app: "lyra", file: temporary(), sealer: Sealer(key: .init(size: .bits256)), tokens: MemoryTokens()) }
}

/// Against the real stack (scripts/e2e.sh gives the address and a prepared account); skipped otherwise.
@Test(.enabled(if: ProcessInfo.processInfo.environment["CLOUDSYNC_URL"] != nil))
func devicesConvergeThroughTheRealServer() async throws {
    let env = ProcessInfo.processInfo.environment
    let url = URL(string: env["CLOUDSYNC_URL"]!)!, email = env["CLOUDSYNC_EMAIL"]!, password = env["CLOUDSYNC_PASSWORD"]!
    let code = Sealer.newRecoveryCode(), fileA = temporary()
    let tokensA = MemoryTokens()
    func device(_ file: URL, _ tokens: MemoryTokens, _ code: String) throws -> CloudSync {
        try CloudSync(url: url, app: "lyra", file: file, sealer: #require(Sealer(recoveryCode: code)), tokens: tokens) { _, mine, theirs in
            Data((String(decoding: mine, as: UTF8.self) + "+" + String(decoding: theirs, as: UTF8.self)).utf8)
        }
    }
    let a = try device(fileA, tokensA, code), b = try device(temporary(), MemoryTokens(), code)
    for d in [a, b] {
        #expect(try await d.signIn(email: email, password: password, device: "test"))
        try await d.allowSync(policyVersion: "test")
    }
    let secret = "PRIVATE-NOTE-7731"
    try await a.set("note", Data(secret.utf8))
    for n in 0..<45 { try await a.set("many\(n)", Data("\(n)".utf8)) }
    try await a.sync()
    #expect(try await b.sync().count == 46)
    #expect(await b.value("note") == Data(secret.utf8))

    // Both edit "note" offline: the merge runs, both ends agree, neither edit is lost.
    try await a.set("note", Data("A".utf8))
    try await b.set("note", Data("B".utf8))
    try await b.sync(); try await a.sync(); try await b.sync()
    #expect(await a.value("note") == Data("A+B".utf8))
    #expect(await b.value("note") == Data("A+B".utf8))

    // Deletion reaches the other device; a restart keeps everything.
    try await a.set("many0", nil)
    try await a.sync(); try await b.sync()
    #expect(await b.value("many0") == nil)
    let restarted = try device(fileA, tokensA, code)
    #expect(await restarted.names.count == 45)
    try await restarted.set("after", Data("1".utf8))
    try await restarted.sync()
    #expect(await restarted.pending == 0)

    // Another key sees nothing readable and says so rather than showing rubbish or overwriting.
    let stranger = try device(temporary(), MemoryTokens(), Sealer.newRecoveryCode())
    #expect(try await stranger.signIn(email: email, password: password, device: "wrong key"))
    try await stranger.allowSync(policyVersion: "test")
    await #expect(throws: CloudError.undecryptable) { try await stranger.sync() }

    // Turning it off keeps the local copy.
    try await b.stopSync()
    #expect(await b.value("note") == Data("A+B".utf8))
    await #expect(throws: CloudError.consentNeeded) { try await b.sync() }

    // On again: a device that had sent everything before must notice the server's copy is gone and send it again.
    await #expect(throws: CloudError.self) { try await a.sync() }
    try await a.allowSync(policyVersion: "test")
    try await a.sync()
    let fresh = try device(temporary(), MemoryTokens(), code)
    #expect(try await fresh.signIn(email: email, password: password, device: "new phone"))
    try await fresh.allowSync(policyVersion: "test")
    try await fresh.sync()
    #expect(await fresh.value("note") == Data("A+B".utf8))
}
