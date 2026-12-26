import CryptoKit
import Foundation

public enum CloudError: Error, Equatable {
    case offline, signInNeeded, consentNeeded, undecryptable
    case refused(Int, String)
}

/// Where the sign-in token lives. An app passes a Keychain-backed store.
public protocol TokenStore: Sendable {
    func read() -> String?
    func write(_ token: String?)
}

/// Offline-first, end-to-end encrypted synchronisation. Nothing is sent until `allowSync` has recorded the person's
/// choice; until then this is only a local store. Local values are always readable, with or without a network.
public actor CloudSync {
    public typealias Merge = @Sendable (_ base: Data?, _ mine: Data, _ theirs: Data) -> Data

    struct Item: Codable {
        var name: String, value: Data? = nil, version = 0, base: Data? = nil, dirty = false, edit = 0
    }
    struct State: Codable { var items: [UUID: Item] = [:], cursor = 0, allowed = false, granted: String? }
    struct Envelope: Codable { var name: String, value: Data }

    private let url: URL, app: String, file: URL, sealer: Sealer, tokens: TokenStore, merge: Merge, session: URLSession
    private var state: State
    private var access: String?
    private var running = false

    /// `merge` decides when two devices changed the same value. By default this device's value wins; the other stays in
    /// the server's (encrypted) version history.
    public init(url: URL, app: String, file: URL, sealer: Sealer, tokens: TokenStore, session: URLSession = .shared, merge: @escaping Merge = { _, mine, _ in mine }) throws {
        let local = ["127.0.0.1", "localhost"].contains(url.host() ?? "")
        guard url.scheme == "https" || local else { throw CloudError.refused(0, "The cloud address must use https.") }
        (self.url, self.app, self.file, self.sealer, self.tokens, self.merge, self.session) = (url, app, file, sealer, tokens, merge, session)
        // A damaged file must not be mistaken for an empty one, so decoding errors are thrown.
        state = FileManager.default.fileExists(atPath: file.path) ? try JSONDecoder().decode(State.self, from: Data(contentsOf: file)) : State()
    }

    // MARK: Local data

    public func value(_ name: String) -> Data? { state.items[sealer.itemID(name)]?.value }
    public var names: [String] { state.items.values.filter { $0.value != nil }.map(\.name).sorted() }
    public var pending: Int { state.items.values.count { $0.dirty } }
    public var isAllowed: Bool { state.allowed }

    /// Saves locally before returning. Nil deletes.
    public func set(_ name: String, _ value: Data?) throws {
        let id = sealer.itemID(name)
        var item = state.items[id] ?? Item(name: name)
        (item.value, item.dirty, item.edit) = (value, true, item.edit + 1)
        state.items[id] = item
        try save()
    }

    private func save() throws {
        var options: Data.WritingOptions = [.atomic]
        #if os(iOS)
        options.insert(.completeFileProtectionUntilFirstUserAuthentication)
        #endif
        try JSONEncoder().encode(state).write(to: file, options: options)
    }

    // MARK: Account

    /// False means a second factor is needed.
    public func signIn(email: String, password: String, secondFactor: String = "", device: String) async throws -> Bool {
        let r = try await send("POST", "/v1/auth/login", ["email": email, "password": password, "second_factor": secondFactor, "device_name": device], token: nil)
        guard let token = r["access_token"] as? String else { return false }
        access = token
        tokens.write(r["refresh_token"] as? String)
        return true
    }

    /// Call only after the person has read what is synchronised and agreed.
    public func allowSync(policyVersion: String) async throws {
        let granted = try await call("PUT", "/v1/me/consents/\(app)", ["policy_version": policyVersion])["granted_at"] as? String
        if let old = state.granted, old != granted { forgetServer() }       // it was off in between: the server's copy was erased
        state.granted = granted
        state.allowed = true
        try save()
    }

    /// Stops at once on this device, then asks the server to erase its copy. Local data stays.
    public func stopSync() async throws {
        state.allowed = false
        forgetServer()
        try save()
        _ = try await call("DELETE", "/v1/me/consents/\(app)")
    }

    private func forgetServer() {
        state.cursor = 0
        for (id, item) in state.items { state.items[id] = Item(name: item.name, value: item.value, dirty: item.value != nil, edit: item.edit + 1) }
    }

    // MARK: Synchronisation

    /// Receives, merges and sends until both sides agree. Safe to interrupt and repeat. Returns the names that changed here.
    @discardableResult
    public func sync(wait: Int = 0) async throws -> Set<String> {
        guard state.allowed else { throw CloudError.consentNeeded }
        guard !running else { return [] }                   // the actor lets calls interleave at every await
        running = true
        defer { running = false }
        var changed = try await pull(wait: pending == 0 ? wait : 0)
        for _ in 0..<20 {
            let more = try await push(&changed)
            if !more { break }
        }
        return changed.union(try await pull(wait: 0))
    }

    private func pull(wait: Int) async throws -> Set<String> {
        var changed = Set<String>(), wait = wait
        while true {
            let r = try await call("GET", "/v1/sync/\(app)?since=\(state.cursor)&wait=\(wait)", timeout: Double(wait) + 30)
            for c in r["changes"] as? [[String: Any]] ?? [] { if let name = try receive(c) { changed.insert(name) } }
            state.cursor = max(state.cursor, r["cursor"] as? Int ?? state.cursor)
            try save()
            wait = 0
            if r["more"] as? Bool != true { return changed }
        }
    }

    private func context(_ id: UUID) -> String { "\(app)/\(id.uuidString.lowercased())" }

    private func receive(_ c: [String: Any]) throws -> String? {
        guard let id = (c["id"] as? String).flatMap(UUID.init), let version = c["version"] as? Int else { throw CloudError.refused(0, "Unexpected reply.") }
        var item = state.items[id]
        if let item, version <= item.version { return nil }
        var theirs: Envelope?
        if let body = c["body"] as? String {
            guard let box = Data(base64Encoded: body), let plain = try? sealer.open(box, for: context(id)),
                  let e = try? JSONDecoder().decode(Envelope.self, from: plain) else { throw CloudError.undecryptable }
            theirs = e
        }
        guard item != nil || theirs != nil else { return nil }
        var new = item ?? Item(name: theirs!.name)
        let before = new.value
        if new.dirty, new.value != theirs?.value {
            // An edit beats a deletion, so nothing the person wrote is lost.
            if let mine = new.value, let their = theirs?.value { new.value = merge(new.base, mine, their) } else { new.value = new.value ?? theirs?.value }
            new.dirty = new.value != theirs?.value
        } else { (new.value, new.dirty) = (theirs?.value, false) }
        (new.version, new.base, new.edit) = (version, theirs?.value, new.edit + 1)
        item = new
        state.items[id] = new
        return before == new.value ? nil : new.name
    }

    /// True when there may be more to send.
    private func push(_ changed: inout Set<String>) async throws -> Bool {
        let batch = state.items.filter { $0.value.dirty }.prefix(20)
        guard !batch.isEmpty else { return false }
        let changes: [[String: Any]] = try batch.map { id, item in
            let body: Any = try item.value.map { try sealer.seal(JSONEncoder().encode(Envelope(name: item.name, value: $0)), for: context(id)).base64EncodedString() } ?? NSNull()
            return ["id": id.uuidString.lowercased(), "kind": "sealed", "base_version": item.version, "body": body]
        }
        let r = try await call("POST", "/v1/sync/\(app)", ["changes": changes])
        guard state.allowed else { throw CloudError.consentNeeded }          // turned off while the request was on its way
        let sent = Dictionary(uniqueKeysWithValues: batch.map { ($0.key, $0.value) })
        for a in r["applied"] as? [[String: Any]] ?? [] {
            guard let id = (a["id"] as? String).flatMap(UUID.init), let version = a["version"] as? Int, let was = sent[id], var now = state.items[id], now.version < version else { continue }
            (now.version, now.base, now.dirty) = (version, was.value, now.edit != was.edit)      // an edit made meanwhile stays unsent
            state.items[id] = now
        }
        for c in r["conflicts"] as? [[String: Any]] ?? [] {
            if c["version"] as? Int == 0, let id = (c["id"] as? String).flatMap(UUID.init) {
                state.items[id]?.version = 0
                state.items[id]?.base = nil
            } else if let name = try receive(c) { changed.insert(name) }
        }
        try save()
        return true
    }

    // MARK: Transport

    private func call(_ method: String, _ path: String, _ body: [String: Any]? = nil, timeout: Double = 30) async throws -> [String: Any] {
        if let access {
            do { return try await send(method, path, body, token: access, timeout: timeout) } catch CloudError.signInNeeded {}
        }
        guard let refresh = tokens.read() else { throw CloudError.signInNeeded }
        let r = try await send("POST", "/v1/auth/refresh", ["refresh_token": refresh], token: nil)
        access = r["access_token"] as? String
        tokens.write(r["refresh_token"] as? String)
        return try await send(method, path, body, token: access, timeout: timeout)
    }

    private func send(_ method: String, _ path: String, _ body: [String: Any]? = nil, token: String?, timeout: Double = 30) async throws -> [String: Any] {
        guard let target = URL(string: path, relativeTo: url) else { throw CloudError.refused(0, "Bad address.") }
        var request = URLRequest(url: target, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: timeout)
        request.httpMethod = method
        if let body {
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let (data, response): (Data, URLResponse)
        do { (data, response) = try await session.data(for: request) } catch is URLError { throw CloudError.offline }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        switch status {
        case 200..<300: return json
        case 401: throw CloudError.signInNeeded
        case 502, 503, 504: throw CloudError.offline
        default: throw CloudError.refused(status, json["detail"] as? String ?? "Refused.")
        }
    }
}
