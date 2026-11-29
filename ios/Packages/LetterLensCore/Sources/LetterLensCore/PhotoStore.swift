import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

/// The scanned pages of a letter, kept only on this device: never uploaded, left out of iCloud
/// backups, and (on iOS) unreadable while the iPhone is locked. One folder per account and letter,
/// one file per page, numbered like the OCR lines' `page`, so line boxes can be drawn on the right page.
/// A letter's photos are deleted with the letter, and when the server no longer lists it (expired).
public struct PhotoStore: Sendable {
    /// Long side of a stored page. Enough to read small print when zoomed in; about 200–400 KB per page.
    public static let maxSide = 2000
    public static let quality = 0.6

    public let root: URL

    public init(root: URL) { self.root = root }

    /// Application Support/LetterPhotos.
    public static var standard: PhotoStore {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return PhotoStore(root: base.appending(path: "LetterPhotos", directoryHint: .isDirectory))
    }

    private func folder(user: String, letter: String) -> URL {
        root.appending(path: user, directoryHint: .isDirectory).appending(path: letter, directoryHint: .isDirectory)
    }

    /// Saves the pages in the order they were read, replacing what was there. Takes a moment
    /// (encoding): call it off the main thread.
    public func save(_ images: [CGImage], user: String, letter: String) throws {
        let fm = FileManager.default
        var rootURL = root
        try fm.createDirectory(at: rootURL, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try rootURL.setResourceValues(values)
        let dir = folder(user: user, letter: letter)
        try? fm.removeItem(at: dir)
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        for (index, image) in images.enumerated() {
            let (data, ext) = try Self.encode(Self.downscaled(image))
            #if os(iOS)
            let options: Data.WritingOptions = [.atomic, .completeFileProtection]
            #else
            let options: Data.WritingOptions = [.atomic]
            #endif
            try data.write(to: dir.appending(path: "page-\(index + 1).\(ext)"), options: options)
        }
    }

    /// The stored pages, page 1 first; empty when the letter was pasted, added elsewhere or before photos were kept.
    public func pages(user: String, letter: String) -> [URL] {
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

    public func delete(user: String, letter: String) {
        try? FileManager.default.removeItem(at: folder(user: user, letter: letter))
    }

    /// Removes the photos of this account's letters that are not in `letters`.
    public func keepOnly(_ letters: Set<String>, user: String) {
        let dir = root.appending(path: user, directoryHint: .isDirectory)
        let stored = (try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)) ?? []
        for url in stored where !letters.contains(url.lastPathComponent) {
            try? FileManager.default.removeItem(at: url)
        }
    }

    static func downscaled(_ image: CGImage) -> CGImage {
        let longest = max(image.width, image.height)
        guard longest > maxSide else { return image }
        let scale = Double(maxSide) / Double(longest)
        let width = Int((Double(image.width) * scale).rounded()), height = Int((Double(image.height) * scale).rounded())
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return image }
        context.interpolationQuality = .high
        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        return context.makeImage() ?? image
    }

    /// HEIC where the device can write it (half the size of JPEG), else JPEG.
    static func encode(_ image: CGImage, types: [(UTType, String)] = [(.heic, "heic"), (.jpeg, "jpg")]) throws -> (Data, String) {
        for (type, ext) in types {
            let data = NSMutableData()
            guard let destination = CGImageDestinationCreateWithData(data, type.identifier as CFString, 1, nil) else { continue }
            CGImageDestinationAddImage(destination, image, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
            if CGImageDestinationFinalize(destination) { return (data as Data, ext) }
        }
        throw CocoaError(.fileWriteUnknown)
    }
}

public extension BBox {
    /// This box (fractions of the page, origin top left) as a rectangle on a page drawn at `size`,
    /// grown by `padding` (a fraction of the page width) on every side.
    func rect(in size: CGSize, padding: Double = 0.004) -> CGRect {
        let pad = padding * size.width
        return CGRect(x: x * size.width - pad, y: y * size.height - pad,
                      width: w * size.width + 2 * pad, height: h * size.height + 2 * pad)
    }
}
