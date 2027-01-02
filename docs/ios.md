# iPhone & iPad · trust & install

[← Overview](../README.md) · [Private HTTPS](private-https.md) · [Android](android.md)

**Before you begin:** Create the owner account on the host and enable
[private-network access](private-https.md#allow-another-device). Use the
host's private address on your phone, not `localhost`.

| System | Quick jump | What changes? |
| --- | --- | --- |
| iOS / iPadOS 16–17 | [Guided steps](#install-and-trust-the-public-certificate) | Profile prompt may appear in Settings or General → VPN & Device Management. |
| iOS / iPadOS 18+ | [Same guided steps](#install-and-trust-the-public-certificate) | Settings layout may move the downloaded-profile prompt. |
| Either | [Home screen](#add-to-home-screen) | “Open as Web App” appears only on some versions. |

The trust steps are the same across these versions. These are *original
illustrations*, not device screenshots.

## Install and trust the public certificate

![Illustrated iPhone journey: download public CA, install in Settings, enable full trust, verify HTTPS](assets/ios-certificate-steps.svg)

1. In **Safari**, use **Set up trusted HTTPS on this device** to download the
   public `ca.crt`. If the page cannot be opened safely, transfer **only
   `.tls/ca.crt`** from the host through a trusted channel and open it on the
   device. Verify its SHA-256 fingerprint against the host's copy through a
   *separate* trusted channel. Never share `.tls/ca.key` or `server.key`.
2. Follow the certificate/profile download prompt. In **Settings**, tap
   **Profile Downloaded** if shown, or check **General → VPN & Device
   Management**. Tap **Install** and follow the device prompts. If Safari
   saved it to Files, open the file there first. Don't install an
   unrecognised profile.
3. **One more step:** go to **Settings → General → About → Certificate
   Trust Settings**. Enable **full trust** for the root certificate you
   installed and confirm. Installing the profile alone isn't enough.
4. Reopen Safari at the exact HTTPS address, without bypassing a warning.
   If it still warns, check the address and both installation/trust steps.

See Apple's [profile installation](https://support.apple.com/en-us/102400)
and [manual certificate trust](https://support.apple.com/en-us/102390)
instructions if your Settings labels differ.

## Add to Home Screen

With the trusted site open in **Safari**, tap **Share → Add to Home
Screen**, enable **Open as Web App** if offered, then tap **Add**. The host
and private network/VPN must still be reachable. A new app window may
ask you to sign in.
