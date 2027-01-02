# Android 10+ · trust & install

[← Overview](../README.md) · [Private HTTPS](private-https.md) · [iPhone & iPad](ios.md)

**Before you begin:** Finish owner setup on the dashboard computer and enable
[private-network access](private-https.md#allow-another-device). Your phone
must reach that computer on a private network or VPN.

| Android version | Quick jump | What changes? |
| --- | --- | --- |
| 10–11 | [Guided steps](#install-the-public-certificate) | Menu names vary by manufacturer; use Settings search. |
| 12 and newer | [Same guided steps](#install-the-public-certificate) | You may see an additional user-CA warning; read it. |
| Any supported version | [Home screen](#add-to-your-home-screen) | Browser install wording varies. |

These are *original illustrations*, not screenshots of a specific phone.

## Install the public certificate

![Illustrated Android journey: download public CA, search Settings, choose CA certificate, verify HTTPS](assets/android-certificate-steps.svg)

1. On the phone, open the dashboard's **private-IP HTTPS address** in Chrome
   (not `localhost`). Use **Set up trusted HTTPS on this device** to download
   the public `ca.crt`. If the page cannot be opened safely yet, transfer
   **only that public file** from the host through a trusted channel. Verify
   its SHA-256 fingerprint against the host's copy through a *separate*
   trusted channel. Never transfer `.tls/ca.key` or `server.key`.
2. In Android **Settings**, search for **Install certificate**. Choose
   **CA certificate** (not a Wi-Fi certificate or personal identity), select
   the downloaded file, and confirm the warning only if you recognise it.
   You may need a screen lock. Manufacturer menu paths vary.
3. Reopen Chrome at the exact HTTPS address. It should load **without a
   certificate warning**. If it still warns, check the address, certificate
   and CA; don't tap through the warning.

On Android 10+, brands may place installation under Security, Privacy or
Encryption & credentials. Search Settings for “certificate” rather than
depending on one path. See [Google's Pixel certificate guide](https://support.google.com/pixelphone/answer/2844832?hl=en).

## Add to your home screen

With the trusted site open in Chrome, choose **Install app** if offered, or
use the browser menu's **Add to Home screen / Install** option. Firefox may
create a shortcut instead. The host and private network/VPN must still be
reachable, and a new app window may need sign-in.
