// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "AstaMacClient",
    platforms: [
        .macOS(.v13),
    ],
    products: [
        .library(name: "AstaMacCore", targets: ["AstaMacCore"]),
        .executable(name: "asta-mac-client", targets: ["AstaMacApp"]),
    ],
    targets: [
        .target(
            name: "AstaMacCore",
            path: "Sources/AstaMacCore"
        ),
        .executableTarget(
            name: "AstaMacApp",
            dependencies: ["AstaMacCore"],
            path: "Sources/AstaMacApp"
        ),
        .testTarget(
            name: "AstaMacCoreTests",
            dependencies: ["AstaMacCore"],
            path: "Tests/AstaMacCoreTests"
        ),
    ]
)
