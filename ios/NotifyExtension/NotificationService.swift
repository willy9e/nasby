import UserNotifications

/// Puts the real words into a notification. It arrives with "Something new on your NAS" and, beside it,
/// what only this phone can read. When that can't be read, the fixed words stay.
final class NotificationService: UNNotificationServiceExtension {
    private var handler: ((UNNotificationContent) -> Void)?
    private var arrived: UNNotificationContent?

    override func didReceive(_ request: UNNotificationRequest, withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void) {
        (handler, arrived) = (contentHandler, request.content)
        guard let content = request.content.mutableCopy() as? UNMutableNotificationContent,
              let data = content.userInfo["n"] as? String, let alert = Push.open(data) else { return give(request.content) }
        (content.title, content.body) = (alert.title, alert.body)
        content.userInfo["path"] = alert.path ?? ""
        give(content)
    }

    override func serviceExtensionTimeWillExpire() {
        if let arrived { give(arrived) }
    }

    /// Once only.
    private func give(_ content: UNNotificationContent) {
        handler?(content)
        handler = nil
    }
}
