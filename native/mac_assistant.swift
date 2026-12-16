import Foundation
import FoundationModels

private struct Request: Decodable {
    let question: String
    let screen: Screen
    let previous: Turn?
    let reference: [String: String]

    struct Screen: Codable {
        let name: String
        let status: String
        let guidance: String
        let settings: [Setting]
    }

    struct Setting: Codable {
        let name: String
        let value: String
        let help: String
    }

    struct Turn: Codable {
        let question: String
        let answer: String
    }
}

private struct Reply: Encodable {
    let status: String
    var answer: String?
}

private func send(_ status: String, answer: String? = nil) throws {
    let data = try JSONEncoder().encode(Reply(status: status, answer: answer))
    print(String(decoding: data, as: UTF8.self))
}

private let model = SystemLanguageModel.default
switch model.availability {
case .available:
    break
case .unavailable(.appleIntelligenceNotEnabled):
    try send("disabled")
    exit(0)
case .unavailable(.modelNotReady):
    try send("not_ready")
    exit(0)
default:
    try send("unavailable")
    exit(0)
}

if CommandLine.arguments == [CommandLine.arguments[0], "--check"] {
    try send("available")
    exit(0)
}

// Read at most one bounded request from the app.
var input = Data()
while input.count <= 16_384,
      let chunk = try FileHandle.standardInput.read(upToCount: 16_385 - input.count),
      !chunk.isEmpty {
    input.append(chunk)
}
guard input.count <= 16_384, let request = try? JSONDecoder().decode(Request.self, from: input),
      !request.question.isEmpty else {
    try send("failed")
    exit(0)
}

let encoder = JSONEncoder()
encoder.outputFormatting = [.sortedKeys]
let screen = String(decoding: try encoder.encode(request.screen), as: UTF8.self)
let reference = String(decoding: try encoder.encode(request.reference), as: UTF8.self)
let prior = String(decoding: try encoder.encode(request.previous), as: UTF8.self)
let session = LanguageModelSession(model: model, instructions: """
    Docking Universal is the name of this desktop application.
    Answer the question about the app or general docking methodology in plain language.
    Use the supplied screen and reference for app settings, features, and file locations.
    If a study detail or app feature is unknown, say so.
    You can describe general scientific principles separately from the app's capabilities.
    Answer directly in two to four sentences. Omit unrelated settings and summaries.
    You are the read-only help assistant inside the app. Your limits are separate
    from the application's features and from the user's ability to operate it.
    If the user asks you to do something, answer the relevant question and say
    "I can explain the steps, but I can't change settings or start a job for you."
    A disabled control in this snapshot can be enabled by the app in another context.
    Mention only limitations relevant to the question. Do not invent study results.
    """)
do {
    let result = try await session.respond(to: """
        Current screen snapshot:
        \(screen)

        Docking methods, outputs, and app capability reference:
        \(reference)

        Previous exchange for this same screen:
        \(prior)

        User question:
        \(request.question)
        """, options: GenerationOptions(temperature: 0.1, maximumResponseTokens: 170))
    try send("answer", answer: result.content)
} catch {
    // Do not surface native error payloads, which may echo prompt data.
    try send("failed")
}
