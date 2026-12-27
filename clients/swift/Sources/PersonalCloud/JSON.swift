import Foundation

/// A JSON value. Objects compare without regard to the order of their keys.
public enum JSON: Equatable, Sendable {
    case null, bool(Bool), int(Int64), number(Double), string(String), array([JSON]), object([String: JSON])

    public subscript(key: String) -> JSON? { if case .object(let o) = self { return o[key] } else { return nil } }
    public var text: String? { if case .string(let s) = self { return s } else { return nil } }
    public var whole: Int? { if case .int(let i) = self { return Int(i) } else { return nil } }
    public var flag: Bool? { if case .bool(let b) = self { return b } else { return nil } }
    public var list: [JSON]? { if case .array(let a) = self { return a } else { return nil } }

    public init(parsing data: Data) throws { self = try JSONDecoder().decode(JSON.self, from: data) }
    /// With sorted keys, so that equal values are equal texts.
    public var canonical: Data {
        let e = JSONEncoder()
        e.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        return (try? e.encode(self)) ?? Data("null".utf8)          // only a number that isn't finite can fail
    }
}

extension JSON: Codable {
    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(Int64.self) { self = .int(v) }
        else if let v = try? c.decode(Double.self) { self = .number(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode([JSON].self) { self = .array(v) }
        else { self = .object(try c.decode([String: JSON].self)) }
    }
    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .null: try c.encodeNil()
        case .bool(let v): try c.encode(v)
        case .int(let v): try c.encode(v)
        case .number(let v): try c.encode(v)
        case .string(let v): try c.encode(v)
        case .array(let v): try c.encode(v)
        case .object(let v): try c.encode(v)
        }
    }
}

extension JSON: ExpressibleByNilLiteral, ExpressibleByBooleanLiteral, ExpressibleByIntegerLiteral, ExpressibleByFloatLiteral, ExpressibleByStringLiteral, ExpressibleByArrayLiteral, ExpressibleByDictionaryLiteral {
    public init(nilLiteral: ()) { self = .null }
    public init(booleanLiteral v: Bool) { self = .bool(v) }
    public init(integerLiteral v: Int64) { self = .int(v) }
    public init(floatLiteral v: Double) { self = .number(v) }
    public init(stringLiteral v: String) { self = .string(v) }
    public init(arrayLiteral v: JSON...) { self = .array(v) }
    public init(dictionaryLiteral v: (String, JSON)...) { self = .object(Dictionary(v, uniquingKeysWith: { $1 })) }
}

/// Three-way merge. Objects merge field by field; an edit beats a deletion; anything else keeps this device's value.
public func merge(base: JSON?, mine: JSON, theirs: JSON) -> JSON {
    if mine == theirs || theirs == base { return mine }
    if mine == base { return theirs }
    guard case .object(let m) = mine, case .object(let t) = theirs else { return mine }
    var old: [String: JSON] = [:], out: [String: JSON] = [:]
    if case .object(let b)? = base { old = b }
    for k in Set(m.keys).union(t.keys) {
        if m[k] == old[k] { out[k] = t[k] }
        else if t[k] == old[k] { out[k] = m[k] }
        else if let a = m[k], let b = t[k] { out[k] = merge(base: old[k], mine: a, theirs: b) }
        else { out[k] = m[k] ?? t[k] }
    }
    return .object(out)
}
