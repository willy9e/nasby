import Foundation
import Photos
import UniformTypeIdentifiers

/// The iPhone's photos as the backup sees them. The tests put others in their place.
struct BackupLibrary: Sendable {
    /// How a photo was when it was looked at. One that's edited later is another one, and is asked about again.
    struct State: Codable, Equatable, Sendable {
        /// When it last changed, in thousandths of a second. That can also be a heart, or an album it was put in.
        var changed: Int64
        var isEdited: Bool
    }

    /// One in the list of all of them. What takes a while to find out is asked for only where it matters.
    struct Listed {
        var id: String
        var changed: Int64
        /// A Live Photo, which has a clip.
        var isLive: Bool
        var isEdited: () -> Bool
        var hasRAW: () -> Bool
    }

    /// One file of a photo.
    struct Source: Sendable {
        var kind: PhotoPart
        var name: String
        /// Gives all of it, some at a time and one after the other. `network`: it may be fetched from iCloud.
        var read: @Sendable (_ network: Bool, _ take: @escaping @Sendable (Data) throws -> Void) async throws -> Void
    }

    struct Photo: Sendable {
        var id: String
        var taken: Date?
        var state: State
        var sources: [Source]
        var name: String { sources.first?.name ?? "" }
    }

    var access: @Sendable () -> PHAuthorizationStatus
    /// Goes through all photos of these albums (nil: all there are), the newest first, and answers how many of the albums aren't there.
    var each: @Sendable (_ albums: [String]?, _ videos: Bool, _ see: (Listed) -> Void) -> Int
    /// Nil: it was deleted since, or isn't one of those that iOS lets the app see.
    var photo: @Sendable (_ id: String) -> Photo?
}

extension BackupLibrary {
    static let photos = BackupLibrary(
        access: { PHPhotoLibrary.authorizationStatus(for: .readWrite) },
        each: { albums, videos, see in
            var wanted: Set<String>?, lost = 0
            if let albums {
                // Of an album iOS gives them in its own order, and one photo can be in two: they're picked out of all of them
                var ids: Set<String> = []
                let there = PHAssetCollection.fetchAssetCollections(withLocalIdentifiers: albums, options: nil)
                there.enumerateObjects { album, _, _ in
                    PHAsset.fetchAssets(in: album, options: nil).enumerateObjects { asset, _, _ in ids.insert(asset.localIdentifier) }
                }
                (wanted, lost) = (ids, max(0, Set(albums).count - there.count))
                if ids.isEmpty { return lost }
            }
            let options = PHFetchOptions()
            options.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
            if !videos { options.predicate = NSPredicate(format: "mediaType == %d", PHAssetMediaType.image.rawValue) }
            let all = PHAsset.fetchAssets(with: options)
            for n in 0..<all.count {
                let asset = all.object(at: n)
                guard asset.mediaType == .image || asset.mediaType == .video, wanted?.contains(asset.localIdentifier) != false else { continue }
                see(Listed(id: asset.localIdentifier, changed: changed(asset), isLive: asset.mediaSubtypes.contains(.photoLive), isEdited: { asset.hasAdjustments },
                           hasRAW: { PHAssetResource.assetResources(for: asset).contains { $0.type == .alternatePhoto } }))
            }
            return lost
        },
        photo: { id in
            guard let asset = PHAsset.fetchAssets(withLocalIdentifiers: [id], options: nil).firstObject else { return nil }
            let its = PHAssetResource.assetResources(for: asset)
            let files = its.map { File(type: $0.type, name: $0.originalFilename, kind: $0.uniformTypeIdentifier) }
            return Photo(id: id, taken: asset.creationDate, state: State(changed: changed(asset), isEdited: asset.hasAdjustments),
                         sources: parts(of: files, isVideo: asset.mediaType == .video).map { part in
                             nonisolated(unsafe) let resource = its[part.at]
                             return Source(kind: part.kind, name: part.name) { try await read(resource, network: $0, take: $1) }
                         })
        })

    struct Album: Identifiable, Sendable, Equatable {
        /// iOS's number for it, as in `PhotoBackup.albums`.
        var id: String
        var name: String
        var count: Int
    }

    /// The albums there are to choose from: Favorites, and those somebody has made. With only some photos allowed iOS may tell of none.
    static func albums() async -> [Album] {
        var found: [Album] = []
        for (type, kind) in [(PHAssetCollectionType.smartAlbum, PHAssetCollectionSubtype.smartAlbumFavorites), (.album, .albumRegular)] {
            let all = PHAssetCollection.fetchAssetCollections(with: type, subtype: kind, options: nil)
            for n in 0..<all.count {
                let album = all.object(at: n)
                found.append(.init(id: album.localIdentifier, name: album.localizedTitle ?? "", count: PHAsset.fetchAssets(in: album, options: nil).count))
            }
        }
        return found
    }

    private static func changed(_ asset: PHAsset) -> Int64 { Int64(((asset.modificationDate ?? asset.creationDate)?.timeIntervalSince1970 ?? 0) * 1000) }

    /// What iOS says of one of a photo's files.
    struct File {
        var type: PHAssetResourceType
        var name: String
        /// "public.heic"
        var kind: String
    }

    /// Which of a photo's files belong to it, and as what. What's left out are iOS's own notes on an edit, and the pictures it keeps for that.
    static func parts(of files: [File], isVideo: Bool) -> [(kind: PhotoPart, at: Int, name: String)] {
        func first(_ types: PHAssetResourceType...) -> Int? { types.lazy.compactMap { type in files.firstIndex { $0.type == type } }.first }
        func isRAW(_ at: Int) -> Bool { UTType(files[at].kind)?.conforms(to: .rawImage) == true }
        var found: [(PhotoPart, Int)] = []
        if isVideo {
            // Without the video as it was taken, the edited one is all there is of it
            guard let main = first(.video, .fullSizeVideo) ?? files.indices.first else { return [] }
            found = [(.video, main)]
            if let edit = first(.fullSizeVideo), edit != main { found.append((.edit, edit)) }
        } else {
            var raw = first(.alternatePhoto)
            guard var main = first(.photo, .alternatePhoto, .fullSizePhoto) ?? files.indices.first else { return [] }
            // Whichever of the two Photos shows: the RAW is the one that is one
            if let other = raw, isRAW(main), !isRAW(other) { (main, raw) = (other, main) }
            found = [(.photo, main)]
            if let clip = first(.pairedVideo) { found.append((.motion, clip)) }
            if let raw, raw != main { found.append((.raw, raw)) }
            if let edit = first(.fullSizePhoto), edit != main { found.append((.edit, edit)) }
            if let clip = first(.fullSizePairedVideo) { found.append((.editMotion, clip)) }
        }
        return found.map { ($0.0, $0.1, named(files[$0.1])) }
    }

    /// A picture saved from another app can have a name without an ending, and by that the NAS knows what it is.
    private static func named(_ file: File) -> String {
        guard (file.name as NSString).pathExtension.isEmpty, let ending = UTType(file.kind)?.preferredFilenameExtension else { return file.name }
        return (file.name.isEmpty ? "Photo" : file.name) + "." + ending
    }

    /// Hears the end of it once. What's read can't be put away (the iPhone is full), and then nobody waits for the rest.
    private final class Reading: @unchecked Sendable {
        private let lock = NSLock()
        private var waits: CheckedContinuation<Void, Error>?
        private var request: PHAssetResourceDataRequestID?
        private var isOver = false

        func begin(_ go: CheckedContinuation<Void, Error>) { lock.withLock { waits = go } }

        func asked(as id: PHAssetResourceDataRequestID) {
            let isLate = lock.withLock {
                request = id
                return isOver
            }
            if isLate { PHAssetResourceManager.default().cancelDataRequest(id) }
        }

        var goesOn: Bool { lock.withLock { !isOver } }

        func end(_ error: Error?) {
            let (go, id) = lock.withLock {
                defer { (waits, isOver) = (nil, true) }
                return (waits, request)
            }
            guard let go else { return }
            guard let error else { return go.resume() }
            if let id { PHAssetResourceManager.default().cancelDataRequest(id) }
            go.resume(throwing: error)
        }
    }

    private static func read(_ resource: PHAssetResource, network: Bool, take: @escaping @Sendable (Data) throws -> Void) async throws {
        let options = PHAssetResourceRequestOptions(), reading = Reading()
        options.isNetworkAccessAllowed = network
        try await withCheckedThrowingContinuation { go in
            reading.begin(go)
            reading.asked(as: PHAssetResourceManager.default().requestData(for: resource, options: options) { data in
                guard reading.goesOn else { return }
                do { try take(data) } catch { reading.end(error) }
            } completionHandler: { reading.end($0) })
        }
    }
}
