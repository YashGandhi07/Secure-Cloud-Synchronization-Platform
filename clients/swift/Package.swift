// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "PersonalCloud",
    platforms: [.macOS(.v13), .iOS(.v16)],
    products: [.library(name: "PersonalCloud", targets: ["PersonalCloud"])],
    targets: [
        .target(name: "PersonalCloud"),
        .executableTarget(name: "device", dependencies: ["PersonalCloud"], path: "Tests/device"),   // driven by tests/supabase/test_languages.py
    ]
)
