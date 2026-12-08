import Foundation
import Security
import Capacitor

@objc(NOVAMTLSPlugin)
public class NOVAMTLSPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "NOVAMTLSPlugin"
    public let jsName = "NOVAMTLS"
    public let pluginMethods: [CAPPluginMethod] = []

    private lazy var novaHost: String? = Self.loadNovaHost()
    private var cachedCredential: URLCredential?

    public override func load() {
        super.load()
        cachedCredential = loadClientCredential()
    }

    private static func loadNovaHost() -> String? {
        guard let configURL = Bundle.main.url(
            forResource: "capacitor.config",
            withExtension: "json"
        ),
        let data = try? Data(contentsOf: configURL),
        let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
        let server = object["server"] as? [String: Any],
        let rawURL = server["url"] as? String,
        let url = URL(string: rawURL),
        url.scheme?.lowercased() == "https"
        else {
            return nil
        }

        return url.host
    }

    public override func handleWKWebViewURLAuthenticationChallenge(
        _ challenge: URLAuthenticationChallenge,
        completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) -> Bool {
        guard let novaHost,
              challenge.protectionSpace.host.caseInsensitiveCompare(novaHost) == .orderedSame else {
            return false
        }

        let method = challenge.protectionSpace.authenticationMethod
        if method == NSURLAuthenticationMethodServerTrust {
            completionHandler(.performDefaultHandling, nil)
            return true
        }

        guard method == NSURLAuthenticationMethodClientCertificate else {
            return false
        }

        if let credential = cachedCredential {
            completionHandler(.useCredential, credential)
            return true
        }

        guard let credential = loadClientCredential() else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return true
        }

        cachedCredential = credential
        completionHandler(.useCredential, credential)
        return true
    }

    private func loadClientCredential() -> URLCredential? {
        guard let identityURL = Bundle.main.url(forResource: "ios_client", withExtension: "p12"),
              let passphraseURL = Bundle.main.url(forResource: "ios_client", withExtension: "passphrase"),
              let data = try? Data(contentsOf: identityURL),
              let rawPassphrase = try? String(contentsOf: passphraseURL, encoding: .utf8) else {
            return nil
        }

        let passphrase = rawPassphrase.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !passphrase.isEmpty else {
            return nil
        }

        let options = [kSecImportExportPassphrase as String: passphrase] as CFDictionary
        var importedItems: CFArray?
        let status = SecPKCS12Import(data as CFData, options, &importedItems)

        guard status == errSecSuccess,
              let items = importedItems as? [[String: Any]],
              let first = items.first,
              let identityValue = first[kSecImportItemIdentity as String] else {
            return nil
        }

        let identity = identityValue as! SecIdentity
        let certificates = first[kSecImportItemCertChain as String] as? [SecCertificate]
        return URLCredential(
            identity: identity,
            certificates: certificates,
            persistence: .forSession
        )
    }
}
