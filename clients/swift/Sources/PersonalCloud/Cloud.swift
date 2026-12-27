// Offline-first synchronisation for iOS and macOS applications. No packages.
//
//   let cloud = try Cloud(url: URL(string: "https://PROJECT.supabase.co")!, key: "sb_publishable_...", app: "northflint", folder: folder)
//   try await cloud.signIn(email: email, password: password); try await cloud.allowSync("2026-12")   // the person's explicit choice
//   try await cloud.put("theme", ["dark": true])                                                       // saved on this device at once, also with no network
//   try await cloud.sync()                                                                             // or: for await _ in cloud.changes() { ... }
//
// The same rules as clients/python/personal_cloud.py, and all clients read each other's data: a change counts as sent only after the
// server confirms it; when two devices changed one item, objects merge field by field; an edit beats a deletion.
import CryptoKit
import Foundation
import Security

public struct CloudError: Error, LocalizedError, Sendable {
    public let status: Int                       // 0: the server wasn't reached, or didn't cause this
    public let message: String
    public var offline = false
    public var errorDescription: String? { message }
    static let offline = CloudError(status: 0, message: "The cloud can't be reached; changes are kept and will be sent later.", offline: true)
}

/// Where the refresh token is kept. The default is the keychain; tests use a value in memory.
public protocol TokenStore: Sendable {
    func load() throws -> String?
    func save(_ token: String?) throws
}
public struct Keychain: TokenStore {
    let account: String
    private var query: [CFString: Any] { [kSecClass: kSecClassGenericPassword, kSecAttrService: "PersonalCloud", kSecAttrAccount: account] }
    public init(account: String) { self.account = account }
    public func load() throws -> String? {
        var found: CFTypeRef?
        let status = SecItemCopyMatching(query.merging([kSecReturnData: true]) { $1 } as CFDictionary, &found)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = found as? Data else { throw CloudError(status: 0, message: "The keychain refused (\(status)).") }
        return String(decoding: data, as: UTF8.self)
    }
    public func save(_ token: String?) throws {
        guard let token else { SecItemDelete(query as CFDictionary); return }
        let value: [CFString: Any] = [kSecValueData: Data(token.utf8), kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
        var status = SecItemUpdate(query as CFDictionary, value as CFDictionary)
        if status == errSecItemNotFound { status = SecItemAdd(query.merging(value) { $1 } as CFDictionary, nil) }
        guard status == errSecSuccess else { throw CloudError(status: 0, message: "The keychain refused (\(status)).") }
    }
}

private struct Item {
    var id: String, name: String, kind: String, value: Data?, version: Int, base: Data?, dirty: Bool, edit: Int, blobs: [String], was: Int
    init(_ r: [Any?]) {
        id = r[0] as! String; name = r[1] as! String; kind = r[2] as! String; value = r[3] as? Data; version = r[4] as! Int; base = r[5] as? Data
        dirty = r[6] as! Int != 0; edit = r[7] as! Int; blobs = (try? JSONDecoder().decode([String].self, from: Data((r[8] as! String).utf8))) ?? []; was = r[9] as! Int
    }
}

public actor Cloud {
    public struct Outcome: Sendable { public let received: Int, sent: Int, pending: Int }
    private static let piece = 4_000_000
    private let url: URL, key: String, app: String, pieces: URL, db: Database, tokens: any TokenStore, session: URLSession
    private let merge: @Sendable (JSON?, JSON, JSON) -> JSON
    private var access: String?
    private var renewing: Task<Void, Error>?
    private var turn: Task<Void, Never>?

    /// `merge` decides what two devices' changes to one item become: (last common value, this device's, the server's).
    public init(url: URL, key: String, app: String, folder: URL, tokens: (any TokenStore)? = nil, merge: @escaping @Sendable (JSON?, JSON, JSON) -> JSON = { PersonalCloud.merge(base: $0, mine: $1, theirs: $2) }) throws {
        self.merge = merge
        guard url.scheme == "https" || (url.scheme == "http" && ["127.0.0.1", "localhost"].contains(url.host())) else { throw CloudError(status: 0, message: "The cloud address must use https.") }
        self.url = url; self.key = key; self.app = app
        self.tokens = tokens ?? Keychain(account: "\(url.host() ?? "")/\(app)")
        pieces = folder.appending(path: "pieces")
        try FileManager.default.createDirectory(at: pieces, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        db = try Database(folder.appending(path: "sync.db"))
        let c = URLSessionConfiguration.ephemeral
        c.timeoutIntervalForRequest = 30
        c.httpShouldSetCookies = false
        session = URLSession(configuration: c, delegate: NoRedirect(), delegateQueue: nil)
    }

    // MARK: Account

    /// False means a second factor is needed. The password is sent once and never kept.
    public func signIn(email: String, password: String, secondFactor: String? = nil, device: String = "Apple device") async throws -> Bool {
        var r = try await send("POST", "/auth/v1/token?grant_type=password", ["email": .string(email), "password": .string(password)])
        if let factor = r["user"]?["factors"]?.list?.first(where: { $0["status"]?.text == "verified" })?["id"]?.text {
            let token = r["access_token"]?.text
            guard let secondFactor else { _ = try await send("POST", "/auth/v1/logout?scope=local", nil, token: token); return false }
            let challenge = try await send("POST", "/auth/v1/factors/\(factor)/challenge", [:], token: token)["id"] ?? .null
            r = try await send("POST", "/auth/v1/factors/\(factor)/verify", ["challenge_id": challenge, "code": .string(secondFactor)], token: token)
        }
        if let before = try state("person"), before != r["user"]?["id"]?.text {         // or one person's unsent data would go into the other's account
            _ = try await send("POST", "/auth/v1/logout?scope=local", nil, token: r["access_token"]?.text)
            throw CloudError(status: 409, message: "This device holds another account's data. Erase it here first.")
        }
        try keep(r)
        _ = try await rpc("device_hello", ["name": .string(device), "app": .string(app)])
        return true
    }
    /// Ends this device's session. Local data stays.
    public func signOut() async throws {
        do { _ = try await call("POST", "/auth/v1/logout?scope=local") } catch let e as CloudError where [401, 403].contains(e.status) {}      // it had ended already
        access = nil
        try tokens.save(nil)
    }
    /// Records the person's consent. Call it only after they have actually agreed.
    public func allowSync(_ policyVersion: String) async throws {
        let granted = try await rpc("consent_give", ["app": .string(app), "policy_version": .string(policyVersion)])["granted_at"]?.text ?? ""
        if let before = try state("granted"), before != granted { try forgetServer() }      // it was off in between, so the server's copy was erased
        try set("granted", granted)
    }
    /// Withdraws consent; the server erases its copy. Local data stays and counts as unsent.
    public func stopSync() async throws {
        _ = try await rpc("consent_withdraw", ["app": .string(app)])
        try forgetServer()
    }
    private func forgetServer() throws {
        try db.together {
            try db.run("delete from state where key like 'uploaded:%'")
            try db.run("update items set version = 0, base = null, dirty = value is not null, edit = edit + 1")
            try set("cursor", "0")
        }
    }
    /// The server came back from a backup, so confirmed changes may be missing there. Everything here is compared again.
    private func serverWentBack(_ restored: String) throws {
        try db.together {
            try db.run("delete from state where key like 'uploaded:%'")
            try db.run("update items set was = max(was, version), version = 0, dirty = dirty or value is not null, edit = edit + 1")
            try set("cursor", "0")
            try set("restored", restored)
        }
    }
    private func keep(_ r: JSON) throws {
        guard let a = r["access_token"]?.text, let refresh = r["refresh_token"]?.text, let person = r["user"]?["id"]?.text else { throw CloudError(status: 0, message: "Unexpected answer.") }
        access = a
        try tokens.save(refresh)
        try set("person", person)
    }

    // MARK: Local data

    public func get(_ name: String) throws -> JSON? {
        guard let value = try db.run("select value from items where name = ? and value is not null", name).first?[0] as? Data else { return nil }
        return try JSON(parsing: value)
    }
    public func names() throws -> [String] { try db.run("select name from items where value is not null order by name").map { $0[0] as! String } }
    /// Edits not confirmed by the server yet.
    public func pending() throws -> Int { try db.run("select count(*) from items where dirty")[0][0] as! Int }
    public func put(_ name: String, _ value: JSON, kind: String = "setting") throws { try write(name, kind, value.canonical, []) }
    public func delete(_ name: String) throws { try write(name, "deleted", nil, []) }

    private func write(_ name: String, _ kind: String, _ value: Data?, _ blobs: [String]) throws {
        // The id comes from the name, so two devices that create "theme" offline are editing one item, not two.
        try db.run("""
            insert into items (id, name, kind, value, blobs, dirty, edit) values (?, ?, ?, ?, ?, 1, 1) on conflict (id) do update set name = excluded.name,
              kind = case when excluded.value is null then kind else excluded.kind end, value = excluded.value, blobs = excluded.blobs, dirty = 1, edit = edit + 1
            """, id(of: name), name, kind, value, encoded(blobs))
        for c in waiting.values { c.yield() }
    }
    private func id(of name: String) -> String {                                                  // UUID version 5
        let space: [UInt8] = [0x6f, 0x0d, 0x1c, 0x1e, 0x3f, 0x0e, 0x4c, 0x62, 0x9a, 0x51, 0x0f, 0x6f, 0x6b, 0x1f, 0x7a, 0x10]
        var h = Array(Insecure.SHA1.hash(data: Data(space) + Data("\(app)/\(name)".utf8)).prefix(16))
        h[6] = h[6] & 15 | 0x50; h[8] = h[8] & 63 | 0x80
        return NSUUID(uuidBytes: h).uuidString.lowercased()
    }
    private func encoded(_ blobs: [String]) -> String { String(decoding: JSON.array(blobs.map(JSON.string)).canonical, as: UTF8.self) }

    /// What was confirmed before this moment is also in a backup whose restore was tested. Newer changes are on the server and on the
    /// devices only; `pending()` counts those that are on this device only.
    public func backedUpUntil() async throws -> Date? { moment(try await rpc("backup_time").text) }

    // MARK: Files

    public func putFile(_ name: String, from file: URL) throws {
        let handle = try FileHandle(forReadingFrom: file)
        defer { try? handle.close() }
        var hashes: [String] = [], size = 0
        while let data = try handle.read(upToCount: Self.piece), !data.isEmpty {
            let h = sha256(data)
            try data.write(to: pieces.appending(path: h), options: .atomic)
            hashes.append(h)
            size += data.count
        }
        let info: JSON = ["file": .string(file.lastPathComponent), "size": .int(Int64(size)), "pieces": .array(hashes.map(JSON.string))]
        try write(name, "file", info.canonical, NSOrderedSet(array: hashes).array as! [String])
    }
    /// Downloads what isn't here yet, checks every piece, then puts the whole file in place at once.
    public func getFile(_ name: String, to file: URL) async throws {
        guard let list = try get(name)?["pieces"]?.list else { throw CloudError(status: 404, message: "No such file.") }
        let partial = file.deletingLastPathComponent().appending(path: ".\(file.lastPathComponent).partial")
        FileManager.default.createFile(atPath: partial.path, contents: nil)
        let out = try FileHandle(forWritingTo: partial)
        for h in list.compactMap(\.text) { try out.write(contentsOf: try await contents(h)) }
        try out.close()
        _ = try FileManager.default.replaceItemAt(file, withItemAt: partial)
    }
    private func contents(_ h: String) async throws -> Data {
        guard h.allSatisfy(\.isHexDigit) else { throw CloudError(status: 0, message: "A damaged file entry.") }
        if let here = try? Data(contentsOf: pieces.appending(path: h)) { return here }
        let path = try await rpc("file_path", ["app": .string(app), "sha256": .string(h)]).text ?? ""
        let data = try await callRaw("GET", "/storage/v1/object/authenticated/files/\(path)")
        guard sha256(data) == h else { throw CloudError(status: 0, message: "A downloaded piece is damaged.") }
        try data.write(to: pieces.appending(path: h), options: .atomic)
        return data
    }
    private func sha256(_ d: Data) -> String { SHA256.hash(data: d).map { String(format: "%02x", $0) }.joined() }

    // MARK: Synchronisation

    /// Receives, merges and sends until both sides agree. Safe to interrupt anywhere and to call again.
    @discardableResult
    public func sync() async throws -> Outcome {
        while let turn { await turn.value }                                                       // one at a time; edits may go on meanwhile
        let work = Task { try await syncNow() }
        turn = Task { _ = await work.result }
        defer { turn = nil }
        return try await work.value
    }
    private func syncNow() async throws -> Outcome {
        var received = try await pull(), sent = 0
        for _ in 0..<20 {
            let (applied, conflicts) = try await push()
            sent += applied
            if applied == 0 && conflicts == 0 { break }
        }
        received += try await pull()
        return Outcome(received: received, sent: sent, pending: try pending())
    }

    private func pull() async throws -> Int {
        var count = 0
        while true {
            let since = Int(try state("cursor") ?? "0") ?? 0
            let r = try await rpc("sync_pull", ["app": .string(app), "since": .int(Int64(since))])
            if let restored = r["restored_at"]?.text, restored != (try state("restored")) {
                if since > 0 { try serverWentBack(restored); continue }
                try set("restored", restored)
            }
            let changes = r["changes"]?.list ?? []
            try db.together {
                for c in changes { try receive(c) }
                try set("cursor", String(r["cursor"]?.whole ?? since))                             // with the data, so a crash can't skip a change
            }
            count += changes.count
            if r["more"]?.flag != true { return count }
        }
    }

    private func item(_ id: String) throws -> Item? { try db.run("select id, name, kind, value, version, base, dirty, edit, blobs, was from items where id = ?", id).first.map(Item.init) }

    private func receive(_ c: JSON) throws {
        guard let id = c["id"]?.text, let version = c["version"]?.whole else { throw CloudError(status: 0, message: "Unexpected answer.") }
        let packed = try c["body"]?.text.flatMap { Data(base64Encoded: $0) }.map(JSON.init(parsing:))
        let row = try item(id), theirs = packed?["value"]?.canonical, sent = c["blobs"]?.list?.compactMap(\.text) ?? []
        if let row, version <= row.version { return }
        var value = theirs, dirty = false, blobs = sent
        if let row {
            let older = row.was > 0 && version <= row.was                                          // this device has seen a later version than the restored server offers
            if older, let at = moment(c["updated_at"]?.text), let restored = moment(try state("restored")), at <= restored {
                if row.value != theirs { value = row.value; dirty = true; blobs = value == nil ? [] : row.blobs }        // straight from the backup: this device's copy is the newer one
            } else if row.dirty, row.value != theirs {
                let base = older ? nil : row.base                                                  // edited since the restore, on top of something old: neither side simply wins
                if !row.blobs.allSatisfy({ FileManager.default.fileExists(atPath: pieces.appending(path: $0).path) }) {
                    value = theirs                                                                 // a file this device only knows of: it wasn't changed here, and couldn't be sent
                } else if theirs != nil, row.value != nil, !(row.blobs + sent).isEmpty {
                    value = row.value                                                              // a file as a whole: a mixture of two is neither. The other stays in the history
                } else if let theirs, let mine = row.value {
                    value = merge(try base.map(JSON.init(parsing:)), try JSON(parsing: mine), try JSON(parsing: theirs)).canonical
                } else if theirs == nil {
                    value = row.value == base ? nil : row.value                                    // an edit beats a deletion: nothing typed is ever lost
                }
                dirty = value != theirs
                if dirty { blobs = value == nil ? [] : row.blobs }
            }
        }
        try db.run("""
            insert into items (id, name, kind, value, version, base, dirty, edit, blobs) values (?, ?, ?, ?, ?, ?, ?, 1, ?) on conflict (id) do update set name = excluded.name, kind = excluded.kind,
              value = excluded.value, version = excluded.version, base = excluded.base, dirty = excluded.dirty, edit = edit + 1, blobs = excluded.blobs, was = 0
            """, id, packed?["name"]?.text ?? row?.name ?? "", c["kind"]?.text ?? "setting", value, version, theirs, dirty, encoded(blobs))
    }
    private func moment(_ s: String?) -> Date? {
        guard let s else { return nil }
        // Microseconds matter here, and Foundation's parser drops them: the seconds and the fraction are read separately.
        let parts = s.split(separator: ".", maxSplits: 1)
        guard parts.count == 2 else { return ISO8601DateFormatter().date(from: s) }
        let digits = parts[1].prefix(while: \.isNumber)
        return ISO8601DateFormatter().date(from: String(parts[0]) + String(parts[1].dropFirst(digits.count)))?.addingTimeInterval(Double("0." + digits) ?? 0)
    }

    private func push() async throws -> (Int, Int) {
        var rows: [Item] = []
        for row in try db.run("select id, name, kind, value, version, base, dirty, edit, blobs, was from items where dirty").map(Item.init) {
            if try await available(row.blobs) { rows.append(row) }
            if rows.count == 20 { break }
        }
        if rows.isEmpty { return (0, 0) }
        for h in rows.flatMap(\.blobs) where try state("uploaded:\(h)") == nil {
            _ = try await callRaw("PUT", "/functions/v1/files/\(app)/\(h)", try Data(contentsOf: pieces.appending(path: h)), type: "application/octet-stream")
            try set("uploaded:\(h)", "1")
        }
        let changes: [JSON] = try rows.map { i in
            let body = try i.value.map { JSON.string(JSON.object(["name": .string(i.name), "value": try JSON(parsing: $0)]).canonical.base64EncodedString()) } ?? .null
            return ["id": .string(i.id), "kind": .string(i.kind), "base_version": .int(Int64(i.version)), "blobs": .array(i.blobs.map(JSON.string)), "body": body]
        }
        let r: JSON
        do { r = try await rpc("sync_push", ["app": .string(app), "changes": .array(changes)]) } catch let e as CloudError {
            if e.status == 422 { try db.run("delete from state where key like 'uploaded:%'") }     // perhaps the server collected an old upload: send contents again
            throw e
        }
        let applied = r["applied"]?.list ?? [], conflicts = r["conflicts"]?.list ?? []
        try db.together {
            for a in applied {
                guard let row = rows.first(where: { $0.id == a["id"]?.text }), let version = a["version"]?.whole else { continue }
                // An edit made while this was on its way stays marked unsent, now on top of the confirmed version.
                try db.run("update items set version = ?, base = ?, was = 0, dirty = (edit <> ?) where id = ? and version < ?", version, row.value, row.edit, row.id, version)
            }
            for c in conflicts {
                if c["version"]?.whole == 0 { try db.run("update items set version = 0, base = null where id = ?", c["id"]?.text) }       // the server no longer has it: create it again
                else { try receive(c) }
            }
        }
        return (applied.count, conflicts.count)
    }
    /// After a restore this device may know of a file it never opened. Only a device that has the contents can send them.
    private func available(_ hashes: [String]) async throws -> Bool {
        for h in hashes where try state("uploaded:\(h)") == nil {
            do { _ = try await contents(h) } catch let e as CloudError where e.status == 404 { return false }
        }
        return true
    }

    // MARK: Live

    private var waiting: [UUID: AsyncStream<Void>.Continuation] = [:]

    /// Keeps in step while the loop over it runs; yields after another device's changes were stored here. iOS suspends apps in the
    /// background: call `sync()` from a BGAppRefreshTask there.
    public nonisolated func changes() -> AsyncStream<Outcome> {
        AsyncStream { out in
            let task = Task {
                let (wake, signal) = AsyncStream.makeStream(of: Void.self, bufferingPolicy: .bufferingNewest(1))
                let me = UUID(), live = Task { await self.listen(signal) }
                await self.register(me, signal)
                var pause = 1.0, signals = wake.makeAsyncIterator()
                while !Task.isCancelled {
                    do {
                        let r = try await self.sync()
                        if r.received > 0 { out.yield(r) }
                        pause = 1
                        _ = await signals.next()                                                    // an edit here, news from the server, or the timer in listen()
                    } catch {
                        try? await Task.sleep(for: .seconds(pause * .random(in: 0.5...1)))                 // not all devices at the same moment
                        pause = min(60, pause * 2)
                    }
                }
                live.cancel()
                await self.register(me, nil)
                out.finish()
            }
            out.onTermination = { _ in task.cancel() }
        }
    }
    private func register(_ id: UUID, _ c: AsyncStream<Void>.Continuation?) { waiting[id] = c }

    /// Hears from the server that something changed, never what. While that fails, it asks for a sync every 5 seconds instead.
    private func listen(_ signal: AsyncStream<Void>.Continuation) async {
        while !Task.isCancelled {
            var socket: URLSessionWebSocketTask?
            do {
                if access == nil { try await refresh() }
                let topic = "realtime:sync:\(try state("person") ?? ""):\(app)", token = access ?? ""
                var parts = URLComponents(url: url.appending(path: "/realtime/v1/websocket"), resolvingAgainstBaseURL: false)!
                parts.scheme = url.scheme == "https" ? "wss" : "ws"
                parts.queryItems = [URLQueryItem(name: "apikey", value: key), URLQueryItem(name: "vsn", value: "1.0.0")]
                let s = session.webSocketTask(with: parts.url!)
                socket = s
                s.resume()
                func say(_ event: String, _ payload: JSON, to: String, ref: String) async throws {
                    try await s.send(.string(String(decoding: JSON.object(["topic": .string(to), "event": .string(event), "payload": payload, "ref": .string(ref), "join_ref": "1"]).canonical, as: UTF8.self)))
                }
                try await say("phx_join", ["config": ["private": true, "broadcast": ["self": false]], "access_token": .string(token)], to: topic, ref: "1")
                let beat = Task {
                    while !Task.isCancelled {
                        try await Task.sleep(for: .seconds(20))
                        if self.access != token { s.cancel(); return }                               // joined with a token that will expire: join again
                        try await say("heartbeat", [:], to: "phoenix", ref: "0")
                    }
                }
                defer { beat.cancel() }
                while true {
                    guard case .string(let text) = try await s.receive() else { continue }
                    let m = try JSON(parsing: Data(text.utf8))
                    guard m["topic"]?.text == topic else { continue }
                    switch m["event"]?.text {
                    case "phx_reply" where m["ref"]?.text == "1":
                        guard m["payload"]?["status"]?.text == "ok" else { access = nil; throw CloudError.offline }
                        signal.yield()
                    case "broadcast": signal.yield()
                    case "phx_error", "phx_close": throw CloudError.offline
                    default: break
                    }
                }
            } catch { socket?.cancel() }
            try? await Task.sleep(for: .seconds(5))
            signal.yield()
        }
        signal.finish()
    }

    // MARK: Transport

    private func state(_ key: String) throws -> String? { try db.run("select value from state where key = ?", key).first?[0] as? String }
    private func set(_ key: String, _ value: String) throws { try db.run("insert into state values (?, ?) on conflict (key) do update set value = excluded.value", key, value) }

    /// Calls one of the project's functions (docs/API.md).
    public func rpc(_ name: String, _ args: [String: JSON] = [:]) async throws -> JSON { try await call("POST", "/rest/v1/rpc/\(name)", .object(args)) }

    private func call(_ method: String, _ path: String, _ body: JSON? = nil) async throws -> JSON {
        let data = try await callRaw(method, path, body?.canonical)
        return data.isEmpty ? .null : try JSON(parsing: data)
    }
    private func callRaw(_ method: String, _ path: String, _ body: Data? = nil, type: String = "application/json") async throws -> Data {
        if let access {
            do { return try await sendRaw(method, path, body, type: type, token: access) } catch let e as CloudError where e.status == 401 {}
        }
        try await refresh()
        return try await sendRaw(method, path, body, type: type, token: access)
    }
    private func refresh() async throws {
        if let renewing { return try await renewing.value }
        let task = Task {
            guard let token = try tokens.load() else { throw CloudError(status: 401, message: "Sign in first.") }
            do { try keep(try await send("POST", "/auth/v1/token?grant_type=refresh_token", ["refresh_token": .string(token)])) } catch let e as CloudError {
                throw e.offline || e.status == 429 ? e : CloudError(status: 401, message: "Sign in again.")
            }
        }
        renewing = task
        defer { renewing = nil }
        try await task.value
    }
    private func send(_ method: String, _ path: String, _ body: JSON?, token: String? = nil) async throws -> JSON {
        let data = try await sendRaw(method, path, body?.canonical, type: "application/json", token: token)
        return data.isEmpty ? .null : try JSON(parsing: data)
    }
    private func sendRaw(_ method: String, _ path: String, _ body: Data?, type: String, token: String?) async throws -> Data {
        var q = URLRequest(url: URL(string: url.absoluteString.trimmingCharacters(in: ["/"]) + path)!)
        q.httpMethod = method
        q.httpBody = body
        q.setValue(key, forHTTPHeaderField: "apikey")
        q.setValue(type, forHTTPHeaderField: "Content-Type")
        if let token { q.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let data: Data, status: Int
        do {
            let (d, r) = try await session.data(for: q)
            (data, status) = (d, (r as? HTTPURLResponse)?.statusCode ?? 0)
        } catch is CancellationError { throw CancellationError() } catch { throw CloudError.offline }
        if [0, 502, 503, 504].contains(status) { throw CloudError.offline }
        guard status < 300 else {
            let said = try? JSON(parsing: data)
            throw CloudError(status: status, message: said?["message"]?.text ?? said?["msg"]?.text ?? "Refused.")
        }
        return data
    }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate, Sendable {
    func urlSession(_: URLSession, task _: URLSessionTask, willPerformHTTPRedirection _: HTTPURLResponse, newRequest _: URLRequest) async -> URLRequest? { nil }
}
