// One device, driven by lines of JSON: {"do": "put", "name": ..., "value": ...}. See tests/supabase/test_languages.py.
import Foundation
import PersonalCloud

struct FileToken: TokenStore {                               // a test must not write to the person's keychain
    let file: URL
    func load() throws -> String? { try? String(contentsOf: file, encoding: .utf8) }
    func save(_ token: String?) throws { try (token ?? "").write(to: file, atomically: true, encoding: .utf8) }
}
let a = CommandLine.arguments, folder = URL(filePath: a[3])
let cloud = try Cloud(url: URL(string: a[1])!, key: a[2], app: "northflint", folder: folder, tokens: FileToken(file: folder.appending(path: "token")))
var live: Task<Void, Never>?

struct Unknown: Error {}

@MainActor func run(_ q: JSON) async throws -> JSON {
    let name = q["name"]?.text ?? ""
    switch q["do"]?.text {
    case "sign_in": return .bool(try await cloud.signIn(email: q["email"]!.text!, password: q["password"]!.text!, secondFactor: q["code"]?.text))
    case "allow": try await cloud.allowSync("test")
    case "sign_out": try await cloud.signOut()
    case "stop_sync": try await cloud.stopSync()
    case "put": try await cloud.put(name, q["value"]!)
    case "delete": try await cloud.delete(name)
    case "get": return try await cloud.get(name) ?? .null
    case "names": return .array(try await cloud.names().map(JSON.string))
    case "pending": return .int(Int64(try await cloud.pending()))
    case "sync": try await cloud.sync()
    case "put_file": try await cloud.putFile(name, from: URL(filePath: q["path"]!.text!))
    case "get_file": try await cloud.getFile(name, to: URL(filePath: q["path"]!.text!))
    case "start": live = Task { for await _ in cloud.changes() {} }
    case "stop": live?.cancel()
    case "merge": return merge(base: q["base"], mine: q["mine"]!, theirs: q["theirs"]!)
    default: throw Unknown()
    }
    return .null
}
while let line = readLine() {
    var answer: JSON
    do { answer = ["ok": try await run(try JSON(parsing: Data(line.utf8)))] }
    catch let e as CloudError { answer = ["error": .string(e.message), "status": .int(Int64(e.status)), "offline": .bool(e.offline)] }
    FileHandle.standardOutput.write(answer.canonical + Data("\n".utf8))
}
