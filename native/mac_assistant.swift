import Foundation
import FoundationModels

private struct Request: Decodable {
    let question: String
    let screen: Screen
    let previous: Turn?
    let reference: [String: String]
    let results: String?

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
    Answer questions about the app or general docking methodology from any workflow screen.
    If the question is about a method or a scientific concept, answer it directly from
    the reference and general docking knowledge. Use the current screen only if the
    user asks about their study, app settings, or how to do something in the app.
    Discuss a method's availability in the app only when asked about app support.
    If an app-specific fact is unknown, say so. Omit unrelated settings.
    Give a direct, concise answer, with more detail when the question calls for it.
    Use plain text, with simple bullets when useful.
    When comparing saved clusters, give the requested leaders and their values at the
    same site in at most four sentences. Do not repeat the numbers in a recap. A lower
    energy ranks better by that docking function. It does not demonstrate a more stable
    pose or a measured binding affinity. A higher CNNscore ranks better by that learned
    model. A cluster’s minimum energy and highest CNNscore can come from different poses.
    Use only the reported numbers, and say when omitted clusters or sites limit an answer.
    Do not claim to have inspected raw coordinates or experimental data.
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

        Saved cluster summary for the selected compound:
        \(request.results ?? "No saved results included in this question.")

        Previous exchange for this same screen and results selection:
        \(prior)

        User question:
        \(request.question)
        """, options: GenerationOptions(temperature: 0.1, maximumResponseTokens: 235))
    try send("answer", answer: result.content)
} catch {
    // Do not surface native error payloads, which may echo prompt data.
    try send("failed")
}
