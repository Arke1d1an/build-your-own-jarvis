// Build Your Own Jarvis for iPhone/iPad: your own assistant (its chat window, voice and HUD) in an app.
// The first time it asks for your assistant's address - best your Tailscale one (https://name.your-tailnet.ts.net),
// which works anywhere. Certificates are checked by iOS itself (a ts.net address has a real one; for a home-network
// address, install and trust your assistant's own certificate). Links that are not your assistant open in Safari.
import SwiftUI
import WebKit

@main
struct AssistantApp: App {
    var body: some Scene {
        WindowGroup {
            AssistantWebView()
                .ignoresSafeArea(.container, edges: .bottom)
                .background(Color(red: 11 / 255, green: 15 / 255, blue: 20 / 255))
                .preferredColorScheme(.dark)
                .onAppear { UIApplication.shared.isIdleTimerDisabled = true }
        }
    }
}

enum Assistant {
    static var url: URL? {
        guard let s = UserDefaults.standard.string(forKey: "url"), !s.isEmpty else { return nil }
        return URL(string: s)
    }

    static func isAssistant(_ u: URL?) -> Bool {
        guard let u, u.scheme == "https", let h = u.host, let base = url else { return false }
        return h.caseInsensitiveCompare(base.host ?? "") == .orderedSame && (u.port ?? 443) == (base.port ?? 443)
    }
}

struct AssistantWebView: UIViewRepresentable {
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.allowsInlineMediaPlayback = true
        cfg.mediaTypesRequiringUserActionForPlayback = []          // spoken replies play by themselves
        cfg.websiteDataStore = .default()
        cfg.applicationNameForUserAgent = "BYOJApp/1.0 (iOS)"
        let uc = cfg.userContentController
        uc.add(context.coordinator, name: "assistant")
        // The start page calls AssistantApp.retry()/setUrl()/openCaHelp() (same page as Android).
        uc.addUserScript(WKUserScript(source: """
            if (location.protocol === 'file:') window.AssistantApp = {
              retry: () => webkit.messageHandlers.assistant.postMessage({a: 'retry'}),
              setUrl: (u) => { const ok = /^(https:\\/\\/)?[^\\s\\/:]+(:\\d+)?\\/?$/i.test(String(u).trim());
                               if (ok) webkit.messageHandlers.assistant.postMessage({a: 'url', v: String(u)}); return ok; },
              openCaHelp: () => webkit.messageHandlers.assistant.postMessage({a: 'ca'}) };
            """, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        // On a phone the HUD starts as its small round head (tap it to expand).
        uc.addUserScript(WKUserScript(source: """
            try { if (location.protocol === 'https:' && !localStorage.getItem('jarvisHud.v1'))
              localStorage.setItem('jarvisHud.v1', JSON.stringify({min: true, face: false})) } catch (e) {}
            """, injectionTime: .atDocumentStart, forMainFrameOnly: true))

        let web = WKWebView(frame: .zero, configuration: cfg)
        web.isOpaque = false
        web.backgroundColor = UIColor(red: 11 / 255, green: 15 / 255, blue: 20 / 255, alpha: 1)
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.allowsBackForwardNavigationGestures = true
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        context.coordinator.web = web
        if let u = Assistant.url { web.load(URLRequest(url: u)) } else { context.coordinator.start(reason: "") }
        return web
    }

    func updateUIView(_ v: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        weak var web: WKWebView?

        func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            let u = a.request.url
            if Assistant.isAssistant(u) || u?.isFileURL == true || ["blob", "data", "about"].contains(u?.scheme ?? "") {
                decisionHandler(.allow); return
            }
            if let u, ["http", "https", "mailto"].contains(u.scheme ?? "") { UIApplication.shared.open(u) }
            decisionHandler(.cancel)
        }

        // Microphone and camera only for your assistant.
        func webView(_ w: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame f: WKFrameInfo,
                     type: WKMediaCaptureType, decisionHandler: @escaping (WKPermissionDecision) -> Void) {
            let ok = origin.protocol == "https" && origin.host.caseInsensitiveCompare(Assistant.url?.host ?? "") == .orderedSame
            decisionHandler(ok ? .grant : .deny)
        }

        func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { failed(e) }
        func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { failed(e) }
        func webViewWebContentProcessDidTerminate(_ w: WKWebView) { w.reload() }

        func failed(_ e: Error) {
            let ns = e as NSError
            if ns.code == NSURLErrorCancelled { return }
            let cert = [NSURLErrorServerCertificateUntrusted, NSURLErrorServerCertificateHasUnknownRoot,
                        NSURLErrorServerCertificateHasBadDate, NSURLErrorServerCertificateNotYetValid,
                        NSURLErrorSecureConnectionFailed].contains(ns.code)
            start(reason: cert ? "cert" : e.localizedDescription)
        }

        func start(reason: String) {
            guard let web, let page = Bundle.main.url(forResource: "start", withExtension: "html") else { return }
            var c = URLComponents(url: page, resolvingAgainstBaseURL: false)!
            c.queryItems = [URLQueryItem(name: "url", value: Assistant.url?.absoluteString ?? ""),
                            URLQueryItem(name: "reason", value: reason)]
            web.loadFileURL(c.url!, allowingReadAccessTo: page.deletingLastPathComponent())
        }

        // Messages from the built-in start page only.
        func userContentController(_ uc: WKUserContentController, didReceive m: WKScriptMessage) {
            guard m.frameInfo.isMainFrame, m.frameInfo.request.url?.isFileURL == true,
                  let d = m.body as? [String: String], let web else { return }
            if d["a"] == "ca", let base = Assistant.url, let u = URL(string: base.absoluteString + "/hands/ca.pem") {
                UIApplication.shared.open(u); return
            }
            if d["a"] == "url", var v = d["v"]?.trimmingCharacters(in: .whitespaces) {
                if !v.contains("://") { v = "https://" + v }
                if let u = URL(string: v), u.scheme == "https", let h = u.host {
                    UserDefaults.standard.set("https://\(h)" + (u.port.map { ":\($0)" } ?? ""), forKey: "url")
                }
            }
            if let u = Assistant.url { web.load(URLRequest(url: u)) }
        }
    }
}
