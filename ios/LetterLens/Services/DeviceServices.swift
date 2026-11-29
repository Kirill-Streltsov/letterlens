import EventKit
import Foundation
import ImageIO
import LetterLensCore
import StoreKit
import SwiftUI
import UniformTypeIdentifiers
import UserNotifications
import Vision
import VisionKit

// MARK: - On-device text recognition (Apple Vision). Images never leave the phone.

enum TextRecognizer {
    static func recognize(_ images: [CGImage]) async throws -> LetterDocument {
        var pages: [[RecognizedLine]] = []
        for image in images {
            pages.append(try await recognizePage(image))
        }
        return DocumentBuilder.build(pages: pages)
    }

    private static func recognizePage(_ image: CGImage) async throws -> [RecognizedLine] {
        try await withCheckedThrowingContinuation { continuation in
            let request = VNRecognizeTextRequest { request, error in
                if let error { continuation.resume(throwing: error); return }
                let observations = request.results as? [VNRecognizedTextObservation] ?? []
                let lines = observations.compactMap { obs -> RecognizedLine? in
                    guard let candidate = obs.topCandidates(1).first else { return nil }
                    let box = obs.boundingBox
                    return RecognizedLine(text: candidate.string, x: box.minX, y: box.minY,
                                          width: box.width, height: box.height, confidence: Double(candidate.confidence))
                }
                continuation.resume(returning: lines)
            }
            request.recognitionLevel = .accurate
            request.recognitionLanguages = ["de-DE"]
            request.usesLanguageCorrection = true
            do {
                try VNImageRequestHandler(cgImage: image).perform([request])
            } catch {
                continuation.resume(throwing: error)
            }
        }
    }
}

/// VisionKit document camera: edge detection, perspective correction, multi-page.
struct DocumentScanner: UIViewControllerRepresentable {
    var onFinish: ([CGImage]) -> Void
    var onCancel: () -> Void

    static var isAvailable: Bool { VNDocumentCameraViewController.isSupported }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let controller = VNDocumentCameraViewController()
        controller.delegate = context.coordinator
        return controller
    }

    func updateUIViewController(_ controller: VNDocumentCameraViewController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        let parent: DocumentScanner
        init(_ parent: DocumentScanner) { self.parent = parent }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan) {
            let images = (0..<min(scan.pageCount, 6)).compactMap { scan.imageOfPage(at: $0).cgImage }
            parent.onFinish(images)
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) { parent.onCancel() }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) {
            parent.onCancel()
        }
    }
}

// MARK: - Letter photos, kept on this iPhone only

/// The scanned pages of a letter, kept only on this iPhone: never uploaded, left out of iCloud
/// backups, and unreadable while the iPhone is locked. One folder per account and letter, one file
/// per page, numbered like the OCR lines' `page`, so line boxes can be drawn on the right page.
/// A letter's photos are deleted with the letter, and when the server no longer lists it (expired).
enum PhotoStore {
    /// Long side of a stored page. Enough to read small print when zoomed in; about 200–400 KB per page.
    static let maxSide = 2000
    static let quality = 0.6

    private static var root: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return base.appending(path: "LetterPhotos", directoryHint: .isDirectory)
    }

    private static func folder(user: String, letter: String) -> URL {
        root.appending(path: user, directoryHint: .isDirectory).appending(path: letter, directoryHint: .isDirectory)
    }

    /// Saves the pages in the order they were read. Runs off the main thread: encoding takes a moment.
    static func save(_ images: [CGImage], user: String, letter: String) async throws {
        try await Task.detached(priority: .utility) {
            let fm = FileManager.default
            var rootURL = root
            try fm.createDirectory(at: rootURL, withIntermediateDirectories: true)
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try rootURL.setResourceValues(values)
            let dir = folder(user: user, letter: letter)
            try fm.createDirectory(at: dir, withIntermediateDirectories: true)
            for (index, image) in images.enumerated() {
                let (data, ext) = try encode(downscaled(image))
                try data.write(to: dir.appending(path: "page-\(index + 1).\(ext)"),
                               options: [.atomic, .completeFileProtection])
            }
        }.value
    }

    /// The stored pages, page 1 first; empty when the letter was pasted, added elsewhere or before photos were kept.
    static func pages(user: String, letter: String) -> [URL] {
        let files = (try? FileManager.default.contentsOfDirectory(at: folder(user: user, letter: letter),
                                                                   includingPropertiesForKeys: nil)) ?? []
        return files
            .compactMap { url -> (Int, URL)? in
                let name = url.deletingPathExtension().lastPathComponent
                guard name.hasPrefix("page-"), let n = Int(name.dropFirst(5)) else { return nil }
                return (n, url)
            }
            .sorted { $0.0 < $1.0 }
            .map(\.1)
    }

    static func delete(user: String, letter: String) {
        try? FileManager.default.removeItem(at: folder(user: user, letter: letter))
    }

    /// Removes the photos of this account's letters that are no longer on the server.
    static func keepOnly(_ letters: Set<String>, user: String) {
        let dir = root.appending(path: user, directoryHint: .isDirectory)
        let stored = (try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)) ?? []
        for url in stored where !letters.contains(url.lastPathComponent) {
            try? FileManager.default.removeItem(at: url)
        }
    }

    private static func downscaled(_ image: CGImage) -> CGImage {
        let longest = max(image.width, image.height)
        guard longest > maxSide else { return image }
        let scale = Double(maxSide) / Double(longest)
        let width = Int(Double(image.width) * scale), height = Int(Double(image.height) * scale)
        guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return image }
        context.interpolationQuality = .high
        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        return context.makeImage() ?? image
    }

    /// HEIC where the device can write it (half the size of JPEG), else JPEG.
    private static func encode(_ image: CGImage) throws -> (Data, String) {
        for (type, ext) in [(UTType.heic, "heic"), (UTType.jpeg, "jpg")] {
            let data = NSMutableData()
            guard let destination = CGImageDestinationCreateWithData(data, type.identifier as CFString, 1, nil) else { continue }
            CGImageDestinationAddImage(destination, image, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
            if CGImageDestinationFinalize(destination) { return (data as Data, ext) }
        }
        throw CocoaError(.fileWriteUnknown)
    }
}

// MARK: - Calendar and reminders

enum ReminderService {
    /// Adds an all-day event with an alarm three days before. Needs write-only calendar access.
    static func addToCalendar(title: String, iso: String, notes: String) async throws {
        let store = EKEventStore()
        guard try await store.requestWriteOnlyAccessToEvents() else {
            throw NSError(domain: "LetterLens", code: 1, userInfo: [NSLocalizedDescriptionKey: "Calendar access was not allowed."])
        }
        guard let date = Deadlines.date(fromISO: iso) else { return }
        let event = EKEvent(eventStore: store)
        event.title = title
        event.notes = notes
        event.isAllDay = true
        event.startDate = Calendar.current.startOfDay(for: date)
        event.endDate = event.startDate
        event.calendar = store.defaultCalendarForNewEvents
        event.addAlarm(EKAlarm(relativeOffset: -3 * 86_400 + 9 * 3_600))
        try store.save(event, span: .thisEvent)
    }

    /// Local notification on the morning three days before the deadline.
    static func scheduleReminder(id: String, title: String, iso: String) async throws -> Date? {
        let center = UNUserNotificationCenter.current()
        guard try await center.requestAuthorization(options: [.alert, .sound]) else { return nil }
        guard let when = Deadlines.reminderDate(for: iso) else { return nil }
        let content = UNMutableNotificationContent()
        content.title = L10n.string("Deadline soon", L10n.stored)
        content.body = title
        content.sound = .default
        let parts = Calendar.current.dateComponents([.year, .month, .day, .hour, .minute], from: when)
        let request = UNNotificationRequest(identifier: id, content: content,
                                            trigger: UNCalendarNotificationTrigger(dateMatching: parts, repeats: false))
        try await center.add(request)
        return when
    }
}

// MARK: - StoreKit 2

@MainActor
final class StoreService {
    static let plusProductID = "app.letterlens.plus.monthly"
    var onVerifiedTransaction: ((String) -> Void)?
    private var updates: Task<Void, Never>?

    func listenForTransactions() {
        updates?.cancel()
        updates = Task { [weak self] in
            for await result in StoreKit.Transaction.updates {
                await self?.handle(result)
            }
        }
    }

    func plusProduct() async throws -> Product? {
        try await Product.products(for: [Self.plusProductID]).first
    }

    /// The app account token binds the purchase to the LetterLens user id; the server checks it.
    func purchase(_ product: Product, userId: String) async throws {
        var options: Set<Product.PurchaseOption> = []
        if let token = UUID(uuidString: userId) { options.insert(.appAccountToken(token)) }
        if case .success(let result) = try await product.purchase(options: options) {
            await handle(result)
        }
    }

    func restore() async throws {
        try await AppStore.sync()
        for await result in StoreKit.Transaction.currentEntitlements { await handle(result) }
    }

    private func handle(_ result: VerificationResult<StoreKit.Transaction>) async {
        guard case .verified(let transaction) = result else { return }
        onVerifiedTransaction?(result.jwsRepresentation)
        await transaction.finish()
    }
}
