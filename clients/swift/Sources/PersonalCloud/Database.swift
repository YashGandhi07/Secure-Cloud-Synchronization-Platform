import Foundation
import SQLite3

/// The little of SQLite that the client needs. Used only from inside the actor `Cloud`.
final class Database {
    private var db: OpaquePointer?

    init(_ file: URL) throws {
        guard sqlite3_open_v2(file.path, &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_FULLMUTEX, nil) == SQLITE_OK else { throw failure() }
        sqlite3_busy_timeout(db, 5000)
        try run("pragma journal_mode = wal")
        try run("pragma synchronous = full")
        try run("""
            create table if not exists items (id text primary key, name text not null, kind text not null, value blob, version int not null default 0, base blob,
              dirty int not null default 0, edit int not null default 0, blobs text not null default '[]', was int not null default 0)
            """)
        try run("create table if not exists state (key text primary key, value text)")
    }
    deinit { sqlite3_close_v2(db) }

    private func failure() -> CloudError { CloudError(status: 0, message: "This device's database failed: " + String(cString: sqlite3_errmsg(db))) }

    @discardableResult
    func run(_ sql: String, _ values: Any?...) throws -> [[Any?]] {
        var s: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &s, nil) == SQLITE_OK else { throw failure() }
        defer { sqlite3_finalize(s) }
        let copy = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
        for (n, value) in values.enumerated() {
            let at = Int32(n + 1)
            switch value {
            case let v as Data: _ = v.withUnsafeBytes { sqlite3_bind_blob(s, at, $0.baseAddress, Int32(v.count), copy) }
            case let v as String: sqlite3_bind_text(s, at, v, -1, copy)
            case let v as Int: sqlite3_bind_int64(s, at, Int64(v))
            case let v as Bool: sqlite3_bind_int64(s, at, v ? 1 : 0)
            default: sqlite3_bind_null(s, at)
            }
        }
        var rows: [[Any?]] = []
        while true {
            switch sqlite3_step(s) {
            case SQLITE_DONE: return rows
            case SQLITE_ROW:
                rows.append((0..<sqlite3_column_count(s)).map { c in
                    switch sqlite3_column_type(s, c) {
                    case SQLITE_INTEGER: Int(sqlite3_column_int64(s, c))
                    case SQLITE_TEXT: String(cString: sqlite3_column_text(s, c))
                    case SQLITE_BLOB: Data(bytes: sqlite3_column_blob(s, c), count: Int(sqlite3_column_bytes(s, c)))
                    default: nil
                    }
                })
            default: throw failure()
            }
        }
    }

    /// Everything inside is stored, or nothing of it.
    func together<T>(_ work: () throws -> T) throws -> T {
        try run("begin immediate")
        do { let r = try work(); try run("commit"); return r } catch { _ = try? run("rollback"); throw error }
    }
}
