# TARS Assistant - Google Play Store Submission Checklist

This guide contains all store listing copy, Data Safety answers, Foreground Service and permission justifications, and Play App Signing instructions for submitting `com.tars.assistant` (v1.4.0 / versionCode 18 / targetSdk 35) to Google Play Console.

---

## 1. Technical Readiness Summary

- **Application ID:** `com.tars.assistant`
- **Version:** `1.4.0` (`versionCode: 18`)
- **Min / Target / Compile SDK:** `24` / `35` / `35` (Android 7.0 through Android 15)
- **Release Format:** Signed Android App Bundle (`TARS-Assistant.aab`) built via `./gradlew bundleRelease`
- **Direct Sideload Format:** Signed APK (`TARS-Assistant.apk`) built via `./gradlew assembleRelease`
- **Network Security:** `usesCleartextTraffic="false"`, `network_security_config.xml` enforcing HTTPS only, plus SHA-256 certificate pinning (`TarsTlsPinning`) for self-hosted local/Tailscale endpoints
- **Backup Security:** `allowBackup="false"`, `data_extraction_rules.xml` (Android 12+), and `full_backup_content.xml` (Android 6-11) excluding `tars_app_config.xml` (`auth_token`, `pinned_cert_sha256`) and local WebView/database state from cloud backups and device-to-device transfers
- **Hardware Compatibility:** `camera`, `camera.autofocus`, and `microphone` declared as `android:required="false"`
- **Privacy Policy URL:** `https://santiagopradorodriguez.github.io/TARS--AI/privacy.html`

---

## 2. Play Console Store Listing Metadata

### Basic App Details
- **App Name:** `TARS Assistant`
- **Default Language:** Spanish (Latin America) (`es-419`) or English (United States) (`en-US`)
- **App or Game:** App
- **Free or Paid:** Free
- **Category:** Productivity (or Tools)
- **Contains Ads:** No
- **In-App Purchases:** No
- **Target Audience:** 18 and over (developers and technical users operating a self-hosted Linux server)
- **Privacy Policy URL:** `https://santiagopradorodriguez.github.io/TARS--AI/privacy.html`
- **Support Website:** `https://santiagopradorodriguez.github.io/TARS--AI/`
- **Source / Issue Tracker:** `https://github.com/santiagopradorodriguez/TARS--AI`

### Spanish (`es-419` / `es-ES`)

- **Short Description (67 / 80 chars):**
  `Controla tu PC Linux y Antigravity por voz segura desde tu celular.`

- **Full Description:**
  ```text
  TARS Assistant es el cliente movil oficial para conectarte de forma privada y cifrada a tu propio servidor TARS ejecutandose en tu PC Linux.

  Disenado con arquitectura 100% local-first y sin intermediarios en la nube, TARS te permite supervisar y controlar sesiones de desarrollo en Antigravity, mantener llamadas de voz bidireccionales y recibir notificaciones instantaneas desde tu red Wi-Fi local o a traves de tu red privada Tailscale.

  FUNCIONES PRINCIPALES
  - Control remoto de Antigravity: gestiona proyectos, conversaciones fijadas, modelos, modo Turbo, tarjetas interactivas y comandos slash desde la palma de tu mano.
  - Llamada de voz bidireccional: conversa con tu asistente con audio en tiempo real y conmutacion rapida entre altavoz, auricular o auriculares Bluetooth.
  - Vinculacion instantanea por QR: escanea el codigo QR generado en tu PC para configurar la direccion HTTPS, el token de autenticacion de 256 bits y la huella SHA-256 del certificado TLS en un solo paso.
  - Conmutacion automatica LAN / Tailscale: detecta automaticamente si estas en casa por Wi-Fi o fuera por Tailscale y elige la ruta mas rapida.
  - Notificaciones nativas en segundo plano: recibe alertas cuando tu agente finaliza una tarea o requiere tu aprobacion interactiva.

  SEGURIDAD Y PRIVACIDAD POR DISENO
  - Trafico estrictamente cifrado por HTTPS y WSS (sin texto plano).
  - TLS Certificate Pinning SHA-256 para servidores locales autofirmados.
  - Sin cuentas de terceros, sin telemetria, sin anuncios y sin servidores del desarrollador: todos tus datos viajan unicamente entre tu telefono y tu propia PC.
  - Credenciales locales excluidas automaticamente de copias de seguridad en la nube y transferencias entre dispositivos.

  REQUISITOS
  - Requiere ejecutar el servidor open-source TARS en tu PC Linux (disponible en GitHub: santiagopradorodriguez/TARS--AI).
  ```

### English (`en-US`)

- **Short Description (69 / 80 chars):**
  `Control your Linux PC and Antigravity securely by voice from Android.`

- **Full Description:**
  ```text
  TARS Assistant is the official Android client for connecting privately and securely to your self-hosted TARS server running on your Linux PC.

  Built with a 100% local-first architecture and zero cloud intermediaries, TARS lets you control Antigravity workspaces, hold real-time bidirectional voice calls, and receive instant task notifications over your local Wi-Fi network or your private Tailscale mesh.

  KEY FEATURES
  - Full Antigravity Remote Control: manage projects, pinned conversations, models, Turbo mode, interactive approval cards, and slash commands directly from your phone.
  - Bidirectional Voice Call: talk to your assistant in real time with speakerphone, earpiece, and Bluetooth headset audio routing.
  - One-Step QR Pairing: scan the QR code displayed on your PC to securely pair the HTTPS endpoint, 256-bit authentication token, and SHA-256 TLS certificate fingerprint.
  - Automatic LAN / Tailscale Failover: automatically selects the fastest reachable path between your home Wi-Fi and your private Tailscale address.
  - Native Background Notifications: receive immediate alerts when an agent completes a task or requests interactive confirmation.

  PRIVACY AND SECURITY BY DESIGN
  - Strictly encrypted HTTPS and WSS transport (cleartext traffic disabled).
  - SHA-256 TLS certificate pinning for self-hosted local certificates.
  - Zero developer servers, zero third-party analytics, zero tracking, and zero ads: all traffic flows exclusively between your Android device and your own PC.
  - Local credentials and TLS fingerprints are excluded from Android cloud backups and device-to-device transfers.

  REQUIREMENTS
  - Requires a self-hosted TARS server running on your Linux PC (open-source repository: github.com/santiagopradorodriguez/TARS--AI).
  ```

---

## 3. Data Safety Form Answers (Play Console -> App Content -> Data Safety)

1. **Does your app collect or share any of the required user data types?**
   - Answer: **No**
   - Rationale: TARS Assistant is a self-hosted client. Neither the developer nor any third-party SDK receives, collects, stores, or shares user data. All audio, prompts, and credentials are transmitted exclusively between the user's Android device and the user's own self-hosted PC server over HTTPS/WSS.
2. **Is all of the user data collected by your app encrypted in transit?**
   - Note: Even though no developer collection occurs, all user-to-self-hosted-PC traffic is strictly encrypted in transit via HTTPS/WSS (`usesCleartextTraffic="false"` and SHA-256 certificate pinning).
3. **Data Deletion & Local Storage Transparency:**
   - Local configuration (`local_ip`, `ts_domain`, `last_working_url`, `auth_token`, `pinned_cert_sha256`) is stored strictly inside app-private `SharedPreferences` (`tars_app_config`) excluded from cloud and D2D backups.
   - Users can delete all local credentials, cookies, and web storage at any time via the in-app **Clear Connection Data** action, Android Settings -> Clear Storage, or by uninstalling the app.

---

## 4. Foreground Service & Sensitive Permission Justifications

Use these declarations in **Play Console -> App Content -> Foreground service permissions** and **App access**:

### `FOREGROUND_SERVICE_DATA_SYNC` (`dataSync`)
- **Justification:** Used by `TarsSyncService` while the user is actively connected to their self-hosted PC server so TARS can poll `/api/sync` over encrypted HTTPS and deliver timely notifications when long-running AI agent tasks complete or require interactive user approval. Displays an ongoing low-priority notification ("TARS en linea") and cleanly stops on Android 15 `onTimeout()` or when the user disconnects.

### `FOREGROUND_SERVICE_MICROPHONE` (`microphone`)
- **Justification:** Activated dynamically only when the user explicitly starts a live bidirectional Voice Call with their self-hosted TARS assistant (`isCallActive == true` and `RECORD_AUDIO` granted). Keeps two-way voice audio streaming uninterrupted when the screen turns off or the user switches apps during a call. Displays an explicit ongoing notification ("TARS en llamada de voz") and immediately releases the microphone foreground service type and audio routing when the call ends.

### `RECORD_AUDIO`
- **Justification:** Requested at runtime to enable user-initiated bidirectional voice calls and optional voice wake-word recognition. The app remains fully functional for text chat and remote control if the user denies microphone access.

### `CAMERA`
- **Justification:** Requested only when the user taps "Scan QR Code" to scan the local pairing QR code displayed by their own PC (containing the HTTPS endpoint, auth token, and TLS certificate SHA-256 fingerprint). Camera frames are processed locally on-device by ZXing and are never stored or transmitted. Manual entry is available if camera permission is denied.

### `POST_NOTIFICATIONS`
- **Justification:** Requested on Android 13+ to display foreground connection/call status and alert the user when their self-hosted assistant finishes a response or needs confirmation.

### App Access Instructions (for Play Reviewers)
- In **Play Console -> App Content -> App access**, select **All or some functionality is restricted** and provide a clear reviewer note explaining:
  - TARS Assistant is a client for a self-hosted open-source Linux server (`https://github.com/santiagopradorodriguez/TARS--AI`).
  - Without a paired server, reviewers can still inspect the first-run pairing screen, QR scanner trigger, LAN scanner UI, and manual HTTPS/Tailscale configuration dialog.
  - If Play Review requests a live demo endpoint, provide a temporary HTTPS demo URL + test token in the Play Console Reviewer Instructions (never commit credentials into the repository).

---

## 5. Release Signing & Upload Instructions (Play App Signing)

Google Play requires a persistent **Upload Key** enrolled in **Play App Signing**. Do **NOT** upload an AAB signed with the CI ephemeral fallback keystore.

### Step 1: Generate a Persistent Upload Keystore (Once, Locally)
```bash
keytool -genkeypair -v \
  -keystore tars-upload.jks \
  -alias tars-upload \
  -keyalg RSA \
  -keysize 2048 \
  -validity 10000
```
Store `tars-upload.jks` and its passwords in a secure password manager (never commit it to git).

### Step 2: Configure GitHub Repository Secrets
Encode the keystore to single-line base64:
```bash
base64 -w 0 tars-upload.jks
```
In GitHub (`Settings -> Secrets and variables -> Actions`), add these four repository secrets:
- `TARS_KEYSTORE_BASE64`: output of `base64 -w 0 tars-upload.jks`
- `TARS_KEYSTORE_PASSWORD`: keystore store password
- `TARS_KEY_ALIAS`: `tars-upload` (or your chosen alias)
- `TARS_KEY_PASSWORD`: key password

### Step 3: Build & Download the Signed AAB
1. Push to `master` (touching `android/**` or `.github/workflows/build_apk.yml`) or trigger **Build TARS Android APK & AAB** manually via `workflow_dispatch`.
2. Verify in the workflow log that the persistent keystore secret branch ran (no ephemeral keystore warning).
3. Download `TARS-Assistant.aab` from the GitHub Actions artifact (`TARS-Assistant-AAB`) or GitHub Release `v1.4.0`.

### Step 4: Upload to Google Play Console
1. Open Google Play Console -> select **TARS Assistant** -> **Testing -> Internal testing** (recommended first) or **Production**.
2. Create a new release and enroll in **Google Play App Signing** (recommended default).
3. Upload `TARS-Assistant.aab`.
4. Verify version code `18`, version name `1.4.0`, and target SDK `35` in the bundle explorer.
5. Complete store listing, Data Safety, Privacy Policy URL, Foreground Service declarations, Content Rating questionnaire, and submit for review.
