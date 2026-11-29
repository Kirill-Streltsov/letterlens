import CoreGraphics
import Foundation
import ImageIO
import Testing
import UniformTypeIdentifiers
@testable import LetterLensCore

private let fixturesDir = URL(fileURLWithPath: #filePath)
    .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    .appendingPathComponent("contracts/fixtures")

private func fixtureLetter() throws -> LetterView {
    let data = try Data(contentsOf: fixturesDir.appendingPathComponent("letter_view.json"))
    return try APIClient.decoder.decode(LetterView.self, from: data)
}

/// A letter as the server returns it: `language` chosen at upload, `shown` the explanation's language.
private func letter(language: String = "en", shown: String, has: [String], status: LetterStatus = .ready) throws -> LetterView {
    var letter = try fixtureLetter()
    letter.language = language
    letter.status = status
    letter.explanation?.language = shown
    letter.explanationLanguages = has
    return letter
}

// MARK: - Photos kept on the device

private func image(width: Int, height: Int) -> CGImage {
    let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
    context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    context.setFillColor(CGColor(red: 0, green: 0, blue: 0, alpha: 1))
    context.fill(CGRect(x: width / 10, y: height / 2, width: width / 2, height: max(1, height / 50)))
    return context.makeImage()!
}

private func pixelSize(_ url: URL) -> (Int, Int)? {
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { return nil }
    return (image.width, image.height)
}

@Suite("Photo store")
struct PhotoStoreTests {
    let store: PhotoStore

    init() {
        store = PhotoStore(root: FileManager.default.temporaryDirectory
            .appending(path: "photostore-\(UUID().uuidString)", directoryHint: .isDirectory))
    }

    @Test func savesPagesInPageOrderAndReadsThemBack() throws {
        try store.save((1...11).map { _ in image(width: 120, height: 170) }, user: "u1", letter: "L1")
        let names = store.pages(user: "u1", letter: "L1").map { $0.deletingPathExtension().lastPathComponent }
        #expect(names == (1...11).map { "page-\($0)" })  // page-10 after page-9, not after page-1
        #expect(store.pages(user: "u1", letter: "L1").allSatisfy { pixelSize($0) != nil })
    }

    @Test func largePagesShrinkToTheLimitKeepingTheShape() throws {
        try store.save([image(width: 3000, height: 4242), image(width: 800, height: 600)], user: "u1", letter: "L1")
        let pages = store.pages(user: "u1", letter: "L1")
        let big = try #require(pixelSize(pages[0]))
        #expect(big.1 == PhotoStore.maxSide)
        #expect(abs(Double(big.0) / Double(big.1) - 3000.0 / 4242.0) < 0.002)
        #expect(pixelSize(pages[1])! == (800, 600))  // small pages stay as they are
    }

    @Test func aPageIsSmall() throws {
        try store.save([image(width: 2480, height: 3508)], user: "u1", letter: "L1")  // A4 at 300 dpi
        let size = try #require(store.pages(user: "u1", letter: "L1").first?.resourceValues(forKeys: [.fileSizeKey]).fileSize)
        #expect(size < 400_000)
    }

    @Test func photosAreLeftOutOfBackups() throws {
        try store.save([image(width: 100, height: 100)], user: "u1", letter: "L1")
        #expect(try store.root.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup == true)
    }

    @Test func savingAgainReplacesTheOldPages() throws {
        try store.save([image(width: 50, height: 50), image(width: 50, height: 50)], user: "u1", letter: "L1")
        try store.save([image(width: 50, height: 50)], user: "u1", letter: "L1")
        #expect(store.pages(user: "u1", letter: "L1").count == 1)
    }

    @Test func deleteAndCleanupTouchOnlyWhatTheyShould() throws {
        for letter in ["L1", "L2", "L3"] { try store.save([image(width: 40, height: 40)], user: "u1", letter: letter) }
        try store.save([image(width: 40, height: 40)], user: "u2", letter: "L9")
        store.delete(user: "u1", letter: "L1")
        #expect(store.pages(user: "u1", letter: "L1").isEmpty)
        store.keepOnly(["L2"], user: "u1")  // L3 expired on the server
        #expect(store.pages(user: "u1", letter: "L2").count == 1)
        #expect(store.pages(user: "u1", letter: "L3").isEmpty)
        #expect(store.pages(user: "u2", letter: "L9").count == 1)  // another account on this device
    }

    @Test func noPhotosIsNotAnError() {
        #expect(store.pages(user: "nobody", letter: "none").isEmpty)
        store.delete(user: "nobody", letter: "none")
        store.keepOnly([], user: "nobody")
    }

    @Test func fallsBackToJPEGWhenTheFirstFormatCannotBeWritten() throws {
        let (data, ext) = try PhotoStore.encode(image(width: 64, height: 64), types: [(.plainText, "txt"), (.jpeg, "jpg")])
        #expect(ext == "jpg")
        #expect(data.starts(with: [0xFF, 0xD8]))  // JPEG start-of-image marker
    }
}

@Suite("Highlight boxes on the photo")
struct HighlightTests {
    @Test func boxIsPlacedOnThePageFromTheTopLeft() {
        let rect = BBox(x: 0.1, y: 0.2, w: 0.5, h: 0.02).rect(in: CGSize(width: 1000, height: 1400), padding: 0)
        #expect(rect == CGRect(x: 100, y: 280, width: 500, height: 28))
    }

    @Test func paddingGrowsEverySide() {
        let rect = BBox(x: 0.1, y: 0.2, w: 0.5, h: 0.02).rect(in: CGSize(width: 1000, height: 1400), padding: 0.004)
        #expect(rect == CGRect(x: 96, y: 276, width: 508, height: 36))
    }

    @Test func documentBuilderBoxesLandOnTheSameLine() {
        // Vision reports boxes from the bottom left; the stored box must point at the same line from the top.
        let line = RecognizedLine(text: "Bitte zahlen Sie", x: 0.1, y: 0.7, width: 0.5, height: 0.02, confidence: 1)
        let doc = DocumentBuilder.build(pages: [[line]])
        let rect = doc.lines[0].bbox!.rect(in: CGSize(width: 100, height: 100), padding: 0)
        #expect(abs(rect.minY - 28) < 0.0001 && abs(rect.height - 2) < 0.0001)
    }
}

// MARK: - Language of a letter screen

@Suite("Letter language")
struct LanguageFlowTests {
    @Test func followsTheLettersOwnLanguageUntilThePickerIsUsed() throws {
        var flow = LanguageFlow(start: "en")
        let step = flow.received(try letter(language: "uk", shown: "en", has: ["en"], status: .processing), asked: "en")
        #expect(step == .follow("uk"))
        #expect(flow.language == "uk")
        #expect(flow.received(try letter(language: "uk", shown: "uk", has: ["en", "uk"]), asked: "uk") == .show)
    }

    @Test func dropsAnAnswerForALanguageTheReaderLeft() throws {
        var flow = LanguageFlow(start: "en")
        let pickedDe = flow.pick("de"), pickedTr = flow.pick("tr")
        #expect(pickedDe && pickedTr)
        #expect(flow.received(try letter(shown: "de", has: ["en", "de"]), asked: "de") == .ignore)
        #expect(flow.language == "tr")
    }

    @Test func pickingTheSameLanguageDoesNothing() {
        var flow = LanguageFlow(start: "en")
        let picked = flow.pick("en")
        #expect(!picked)
        #expect(!flow.userPicked)
    }

    @Test func requestsAMissingLanguageOnceAndWaitsForIt() throws {
        var flow = LanguageFlow(start: "en")
        _ = flow.pick("de")
        #expect(flow.received(try letter(shown: "en", has: ["en"]), asked: "de") == .request("de"))
        flow.requestSent("de")
        // While it is being written the answers say processing: keep showing, do not ask again.
        #expect(flow.received(try letter(shown: "en", has: ["en"], status: .processing), asked: "de") == .show)
        #expect(flow.received(try letter(shown: "de", has: ["en", "de"]), asked: "de") == .show)
        #expect(flow.language == "de")
    }

    @Test func aRunThatEndsWithoutTheLanguageGoesBackAndSaysSo() throws {
        var flow = LanguageFlow(start: "en")
        _ = flow.pick("de")
        flow.requestSent("de")
        let step = flow.received(try letter(shown: "en", has: ["en"]), asked: "de")
        #expect(step == .unavailable(missing: "de", shown: "en"))
        #expect(flow.language == "en")
        // Picking it again later asks again instead of failing at once.
        _ = flow.pick("de")
        #expect(flow.received(try letter(shown: "en", has: ["en"]), asked: "de") == .request("de"))
    }

    @Test func aRequestTheServerRefusedIsAskedAgainWhenTheOtherRunIsDone() throws {
        var flow = LanguageFlow(start: "en")
        _ = flow.pick("tr")
        // 409: requestSent is not called. The next ready answer asks again.
        #expect(flow.received(try letter(shown: "en", has: ["en"], status: .processing), asked: "tr") == .show)
        #expect(flow.received(try letter(shown: "en", has: ["en", "de"]), asked: "tr") == .request("tr"))
    }

    @Test func afterPickingTheLettersLanguageIsNotFollowedAnyMore() throws {
        var flow = LanguageFlow(start: "en")
        _ = flow.pick("ar")
        #expect(flow.received(try letter(language: "uk", shown: "ar", has: ["en", "ar", "uk"]), asked: "ar") == .show)
        #expect(flow.language == "ar")
    }
}

// MARK: - API client

/// Answers every request of the session with the next canned reply and records the requests.
private final class StubProtocol: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var replies: [(Int, String)] = []
    nonisolated(unsafe) static var requests: [URLRequest] = []
    private static let lock = NSLock()

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        var recorded = request
        if recorded.httpBody == nil, let stream = request.httpBodyStream {
            stream.open()
            var data = Data()
            var buffer = [UInt8](repeating: 0, count: 4096)
            while stream.hasBytesAvailable {
                let n = stream.read(&buffer, maxLength: buffer.count)
                if n <= 0 { break }
                data.append(buffer, count: n)
            }
            stream.close()
            recorded.httpBody = data
        }
        let (status, body) = Self.lock.withLock {
            Self.requests.append(recorded)
            return Self.replies.removeFirst()
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}

private struct DevHeader: AuthHeaderProvider {
    func headers() async throws -> [String: String] { ["X-Dev-User": "anna"] }
}

@Suite("API client", .serialized)
struct APIClientTests {
    let api: APIClient

    init() {
        StubProtocol.replies = []
        StubProtocol.requests = []
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubProtocol.self]
        api = APIClient(baseURL: URL(string: "https://api.test")!, auth: DevHeader(), session: URLSession(configuration: configuration))
    }

    private func json(_ request: URLRequest) throws -> [String: Any] {
        try JSONSerialization.jsonObject(with: request.httpBody ?? Data()) as? [String: Any] ?? [:]
    }

    @Test func loadsALetterInALanguage() async throws {
        let body = try String(contentsOf: fixturesDir.appendingPathComponent("letter_view.json"), encoding: .utf8)
        StubProtocol.replies = [(200, body)]
        let letter = try await api.letter(id: "L1", language: "de")
        let request = try #require(StubProtocol.requests.first)
        #expect(request.url?.absoluteString == "https://api.test/v1/letters/L1?lang=de")
        #expect(request.value(forHTTPHeaderField: "X-Dev-User") == "anna")
        #expect(letter.status == .ready)
    }

    @Test func createsALetterWithTheIdempotencyKeyAndSnakeCaseBody() async throws {
        StubProtocol.replies = [(202, #"{"id":"L9","status":"received","expires_at":"2026-12-30T10:00:00Z"}"#)]
        let doc = DocumentBuilder.fromText("Finanzamt Bochum")
        let created = try await api.createLetter(doc, language: "uk", idempotencyKey: "key-1")
        let request = try #require(StubProtocol.requests.first)
        #expect(request.httpMethod == "POST")
        #expect(request.value(forHTTPHeaderField: "Idempotency-Key") == "key-1")
        #expect(request.value(forHTTPHeaderField: "Content-Type") == "application/json")
        let sent = try json(request)
        #expect(sent["language"] as? String == "uk")
        #expect((sent["document"] as? [String: Any])?["ocr_engine"] as? String == "paste")
        #expect(created.id == "L9")
    }

    @Test func serverErrorsKeepTheirStatusAndCode() async throws {
        StubProtocol.replies = [(409, #"{"code":"not_ready","message":"the letter is still being processed"}"#)]
        await #expect(throws: APIError(status: 409, code: "not_ready", message: "the letter is still being processed")) {
            try await api.requestExplanation(id: "L1", language: "tr")
        }
    }

    @Test func anErrorPageThatIsNotJSONStillBecomesAnAPIError() async throws {
        StubProtocol.replies = [(502, "<html>Bad gateway</html>")]
        await #expect(throws: APIError(status: 502, code: "http_502", message: "Request failed (502)")) {
            _ = try await api.letters()
        }
    }

    @Test func noContentIsSuccess() async throws {
        StubProtocol.replies = [(204, "")]
        try await api.deleteLetter(id: "L1")
        #expect(StubProtocol.requests.first?.httpMethod == "DELETE")
    }
}
