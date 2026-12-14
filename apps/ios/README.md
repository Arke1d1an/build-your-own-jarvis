# iPhone / iPad app

Apple only installs apps built with Xcode on a Mac (or from the App Store), so you build this one yourself. It's free with
a normal Apple ID. Apps signed with a free account must be re-installed every 7 days; a paid developer account
lasts a year.

1. On a Mac with Xcode: `brew install xcodegen`, then `cd apps/ios && xcodegen && open Assistant.xcodeproj`.
2. In Xcode, open **Signing & Capabilities**. Set **Team** to your Apple ID and set the bundle identifier to something
   of your own (for example `com.yourname.assistant`).
3. Plug in your iPhone, select it at the top, and press **Run**. On the phone, go to Settings > General >
   VPN & Device Management and trust your developer certificate.
4. Open the app and enter your assistant's address. The Tailscale one (`https://name.your-tailnet.ts.net`) is best.
