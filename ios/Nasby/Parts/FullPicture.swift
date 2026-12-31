import ImageIO
import SwiftUI

/// The file itself, for looking closer than the NAS's large preview goes. It's decoded no bigger than a screen
/// has use for: a 100-megapixel photo as it is would take more memory than the app gets.
enum FullPicture {
    /// The most pixels on the long side.
    static let longest = 6000
    /// Past this the file isn't fetched to be looked at.
    static let most: Int64 = 300 << 20

    /// Where it is, for one that's a picture among the NAS's own files. Immich's originals the app can't get.
    static func address(of shot: Shot, on client: NasbyClient) -> URL? {
        guard !shot.isVideo, (shot.bytes ?? 0) <= most else { return nil }
        if let album = shot.inAlbum { return client.albumFileURL(album.album, item: album.item.id) }
        if case .nas(let id) = shot.home { return client.fileURL(id) }
        return nil
    }

    /// Whether a picture zoomed this far is shown with more pixels of the screen than the preview has: the
    /// preview's sides are in pixels, the box in points.
    static func isNeeded(scale: CGFloat, preview: CGSize, box: CGSize, pixelsPerPoint: CGFloat) -> Bool {
        guard scale > 1.01, preview.width > 0, preview.height > 0, box.width > 0, box.height > 0 else { return false }
        let fit = min(box.width / preview.width, box.height / preview.height)
        return preview.width * fit * scale * pixelsPerPoint > preview.width * 1.02
    }

    /// Turned the way it was taken, and no longer than `longest`. HEIC and RAW are read by iOS itself.
    nonisolated static func decode(_ file: URL, longest: Int = longest) -> UIImage? {
        let lazy = [kCGImageSourceShouldCache: false] as CFDictionary
        let small = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                     kCGImageSourceShouldCacheImmediately: true, kCGImageSourceThumbnailMaxPixelSize: longest] as CFDictionary
        guard let source = CGImageSourceCreateWithURL(file as CFURL, lazy), let image = CGImageSourceCreateThumbnailAtIndex(source, 0, small) else { return nil }
        #if os(macOS)
        return UIImage(cgImage: image, size: CGSize(width: image.width, height: image.height))
        #else
        return UIImage(cgImage: image)
        #endif
    }

    /// Nil when it can't be had: the preview stays. In Low Data Mode it isn't fetched.
    static func load(_ shot: Shot, from client: NasbyClient) async -> UIImage? {
        guard let url = address(of: shot, on: client) else { return nil }
        var asks = client.authorized(url)
        asks.allowsConstrainedNetworkAccess = false
        guard let file = try? await client.download(url, asking: asks) else { return nil }
        defer { try? FileManager.default.removeItem(at: file) }
        guard !Task.isCancelled else { return nil }
        return await Task.detached(priority: .userInitiated) { decode(file) }.value
    }
}

extension UIImage {
    /// Its sides in pixels.
    var pixels: CGSize {
        #if os(macOS)
        size
        #else
        CGSize(width: size.width * scale, height: size.height * scale)
        #endif
    }
}
