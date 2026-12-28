import SwiftUI

/// The package a file is about, with the way to where it can be followed: what the web app shows over a shipping label's
/// details. Nasby itself asks nobody about it: the page opens in the browser, when it's tapped.
struct ShippingCard: View {
    var shipping: ItemExtras.Shipping

    var body: some View {
        TitledCard(title: Self.title(shipping)) {
            VStack(alignment: .leading, spacing: 9) {
                if let direction = shipping.direction, !direction.isEmpty { OutlineChip(text: direction) }
                if let number = shipping.number, !number.isEmpty {
                    FileFactRow(label: "Number") { Text(number).monospaced().textSelection(.enabled) }
                }
                if let line = shipping.from?.line, !line.isEmpty { FileFactRow(label: "From") { Text(line) }.accessibilityElement(children: .combine) }
                if let line = shipping.to?.line, !line.isEmpty { FileFactRow(label: "To") { Text(line) }.accessibilityElement(children: .combine) }
                if let weight = shipping.weight, !weight.isEmpty { FileFactRow(label: "Weight") { Text(weight) }.accessibilityElement(children: .combine) }
            }
            if let page = shipping.page {
                Link(destination: page) { Label("Track package", systemImage: "shippingbox") }
                    .buttonStyle(.quiet)
                    .accessibilityIdentifier("trackPackage")
                Insight.Note(Self.leads(shipping))
            }
        }
        .accessibilityIdentifier("shippingCard")
    }

    /// "UPS Ground"
    nonisolated static func title(_ shipping: ItemExtras.Shipping) -> String {
        [shipping.carrierName, shipping.service ?? ""].filter { !$0.isEmpty }.joined(separator: " ")
    }

    nonisolated static func leads(_ shipping: ItemExtras.Shipping) -> String {
        shipping.direct == false ? "Opens 17TRACK, which follows this carrier's packages." : "Opens \(shipping.carrierName)'s own page with this number."
    }
}
