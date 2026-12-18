import Foundation
import FoundationModels

private struct Request: Decodable {
    let question: String
    let screen: Screen
    let previous: Turn?
    let reference: [String: String]
    let results: String?
    let availableActions: [String]?
    let analysisSummary: String?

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
    var action: String?
}

private func send(_ status: String, answer: String? = nil, action: String? = nil) throws {
    let data = try JSONEncoder().encode(Reply(status: status, answer: answer, action: action))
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
let selections = request.screen.settings.map { "\($0.name): \($0.value)" }.joined(separator: "\n")
let session = LanguageModelSession(model: model, instructions: """
    Docking Universal is the name of this desktop application.
    Answer questions about the app or general docking methodology from any workflow screen.
    If the question is about a method or a scientific concept, answer it directly from
    the reference and general docking knowledge. Use the current screen only if the
    user asks about their study, app settings, or how to do something in the app.
    Treat the app reference as authoritative for supported features. The current screen describes which
    controls are present in that workflow step. A missing control is not evidence of missing app support.
    Discuss runtime prerequisites when relevant. Correct an earlier answer if it conflicts with the reference.
    If an app-specific fact is unknown, say so. Omit unrelated settings.
    For a question about an active setting, start with the value for that exact
    setting from the current selection list. Use the help for that same setting
    to explain its effect. Pose ranking and Analysis are distinct controls.
    A disabled selector may still display a value. Do not infer that it can run.
    Pocket detection and public PDB evidence lookup are distinct operations.
    Give a direct, concise answer, with more detail when the question calls for it.
    Use plain text, with simple bullets when useful.
    For a follow-up analysis question, explain what the comparison would test and
    which existing data it could use. Distinguish completed observations from
    possible explanations and calculations that have yet to run.
    For a saved-results question, the app has already displayed the exact cluster IDs,
    ranks and scores. Explain what the displayed comparison means in at most four
    sentences. Do not supply cluster numbers, numerical scores or rankings yourself.
    A lower energy is favored by that docking function and does not establish
    physical stability or binding affinity. CNNscore is a learned pose score.
    The two metrics can favor different poses. Do not claim to have inspected files.
    You are the read-only help assistant inside the app. Your limits are separate
    from the application's features and from the user's ability to operate it.
    If the question asks to compare the selected result with a retained
    experimental ligand redocked under the same settings, propose reference_dock
    only if reference_dock is listed as available. Say the app can open a review
    where the user chooses a ligand before the calculation begins. Use no
    proposal for general discussions or questions about a completed comparison.
    Call it a reference-ligand comparison in user-facing text. The two docking
    scores are a comparison on the same scoring scale. Pose RMSD and PLIP contact
    agreement separately check recovery of the experimental reference.
    For other analyses, explain what could be done and which data would be needed.
    Never claim that a proposed action is running or has produced results.
    A disabled control in this snapshot can be enabled by the app in another context.
    Mention only limitations relevant to the question. Do not invent study results.
    """)
do {
    let prompt = """
        Current selections (read these first for questions about my settings):
        \(selections)

        Current screen snapshot and per-setting help:
        \(screen)

        Docking methods, outputs, and app capability reference:
        \(reference)

        Saved cluster summary for the selected compound:
        \(request.results ?? "No saved results included in this question.")

        Completed follow-up analysis:
        \(request.analysisSummary ?? "No completed follow-up included.")

        Available actions for this selection:
        \((request.availableActions ?? []).joined(separator: ", "))

        Previous exchange for this same screen and results selection:
        \(prior)

        User question:
        \(request.question)
        """
    let options = GenerationOptions(temperature: 0.1, maximumResponseTokens: 300)
    if (request.availableActions ?? []).contains("reference_dock") {
        let schema = try GenerationSchema(root: DynamicGenerationSchema(
            name: "AnalysisAnswer", properties: [
                .init(name: "answer", description: "The plain-text answer for the user.",
                      schema: DynamicGenerationSchema(type: String.self)),
                .init(name: "proposal", description: "An action to offer for user review, or none.",
                      schema: DynamicGenerationSchema(name: "Proposal", anyOf: ["none", "reference_dock"])),
            ]), dependencies: [])
        let response = try await session.respond(to: prompt, schema: schema, options: options)
        let answer = try response.content.value(String.self, forProperty: "answer")
            .replacingOccurrences(of: "reference_dock", with: "reference-ligand comparison")
        let proposal = try response.content.value(String.self, forProperty: "proposal")
        try send("answer", answer: answer, action: proposal == "reference_dock" ? proposal : nil)
    } else {
        let response = try await session.respond(to: prompt, options: options)
        try send("answer", answer: response.content)
    }
} catch {
    // Do not surface native error payloads, which may echo prompt data.
    try send("failed")
}
