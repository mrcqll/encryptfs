# Milestone 2 reviewer and submission notes

## Reviewer access

- [Public AWS deployment](https://18-191-154-198.sslip.io/)
- [Create a disposable reviewer account](https://18-191-154-198.sslip.io/register/)
- [GitHub repository on main](https://github.com/mrcqll/encryptfs/tree/main)
- [Project README](../README.md) and [AWS deployment instructions](aws.md)
- [Passing main-branch CI for the submitted application](https://github.com/mrcqll/encryptfs/actions/runs/48471888352)

Use a small synthetic file and a separate browser profile for the signed-out recipient. Create a fresh share link during the walkthrough.

## Implementation and verification

| Proposal | Implementation and expected outcome | Verification |
| --- | --- | --- |
| US-01, US-02 | Valid email and strong password create a sign-in. Case-insensitive duplicates, invalid emails and weak passwords are rejected. Bad sign-ins give a generic message and logout clears the session. | Django registration, authentication, session, private profile photo and password-confirmed account deletion tests |
| US-03, US-04, US-05 | A file within the upload limit appears on the owner's dashboard with its original display name, size and upload time. Storage contains authenticated ciphertext. The owner retrieves the exact bytes and filename as an attachment. | Django tests verify the limit boundary, storage, metadata, download headers and bytes. |
| US-06, US-07 | A signed-out recipient downloads the linked file. Owners can choose a reusable or one-time link. The Share links sidebar page shows each owner's link statuses across their files. A file can receive a new link once its active links have expired, been revoked, or been used up. Invalid, expired, revoked and already used one-time shares return the same denial. The owner retains access after revocation. | Django tests verify download, timestamp-driven expiration, invalid tokens, revocation, one-time redemption and duplicate submission prevention. |
| US-08 | Uploads, downloads, share creation, shared downloads, revocation and deletion appear in the owner's recent activity. Owners can clear their own activity history after confirmation. | Django tests check event types, absence of tokens, owner-only clearing and isolation from another account. |
| MU-01 | Owner-scoped queries cover files, share management and activity. Private mutations require POST and CSRF. | A second account receives 404 for attempts on another owner's file. Anonymous private access redirects to sign-in. CSRF and method tests exercise the mutation routes. |
| MU-02 | Django hashes passwords. A database-backed fixed-minute counter allows eight login submissions per peer address. Denial and throttling messages contain no credentials or raw address. | Deterministic counter tests check generic errors, HTTP 429 and rollover. |
| MU-03, MU-04 | The upload handler limits in-memory buffering. A UUID identifies each private database object. Upload content has no public route and downloads are binary attachments with nosniff. | Tests check acceptance at the limit, rejection above it, no legacy upload URL, and attachment headers. |
| MU-05, MU-06 | Forms validate fields and database queries use the Django ORM. Templates escape filenames, and the CSP limits script and style to same origin and disallows framing. | Tests exercise invalid form input, escaping and response headers. |
| MU-07 | Share tokens use a 32-byte HMAC of a random request identifier scoped to the file. The database stores the token's SHA-256 digest. Shares are checked on every redemption with a limit of 30 submissions per peer address per minute. | Tests cover digests, status, rate limits and token-free activity. |
| MU-08 | AES-256-GCM uses a fresh 96-bit random nonce and authenticates the upload and storage identifiers. The application loads the key through separate environment configuration. | Tests compare nonces, recover exact bytes and deny missing or corrupted ciphertext without recording a successful download. |
| Upgrade | Existing account and upload records survive migrations. Plaintext conversion succeeds per record and can be retried without duplicating data. | Migration tests run from the prototype schema. Command tests check ownership, exact bytes and retry after a missing source. |

### Release verification

- The public AWS host redirected HTTP to HTTPS and served registration and static CSS with a trusted TLS certificate. A public Chrome walkthrough with disposable accounts verified registration, sign-in, upload, exact filename and byte recovery, signed-out sharing, revocation, second-account denial and activity. The disposable accounts and their files were removed after verification.
- The Milestone 1 baseline passed Django checks and ran zero tests. The milestone passes Django checks, the migration drift check and 32 tests. Fresh Python and Compose setups applied migrations and collected static assets.
- A headless Chrome walkthrough against Compose and against a separate local HTTPS instance exercised registration, sign-in, private upload, exact byte and filename recovery, signed-out sharing, revocation, second-account denial, activity and deletion. Browser request URLs contained no share token.
- The HTTPS configuration enables host-level HSTS. Django's deploy check reports the optional subdomain coverage and preload settings, which depend on the final hosting domain.

### Design and limits

- New file contents live in a separate object table in a private SQLite database. Upload, object and audit writes share a transaction. Deletion removes the object and its share records in the same transaction while retaining the owner's activity. File names, sizes and other metadata remain readable in the database.
- The raw share token appears once in the owner's link after a redirect. Refreshing the page and retrying the same form submission cannot create a duplicate. Its URL fragment stays in the browser and is submitted in a CSRF-protected POST body. The shared page removes the fragment from the address bar after reading it. A same-origin referrer policy protects cross-origin navigation and preserves HTTPS CSRF checks. Sensitive responses use no-store. Disable request-body logging and proxy debugging in hosted environments.
- Security logs record private resource and share denials and login failures with constant messages. Owner history records successful response preparation, since the server cannot confirm that a recipient saved a download. The page shows the latest 100 events.
- This milestone has no malware scanner, email verification, password reset, per-user storage quota, or automated key rotation. Treat downloaded content as untrusted. A holder can forward a valid link or keep bytes they already received. Revocation blocks subsequent redemption requests.
- File encryption and decryption buffer one bounded file in memory. The SQLite configuration targets a single instance and small reviewer workloads. Configure upstream body limits and client-specific rate limits for a public deployment. Fixed windows allow bursts around minute boundaries. File contents are encrypted at rest, and the application decrypts them on authorized requests.

## Demo outline for a 5–8 minute recording

1. **0:00–1:00 — Architecture.** Show the browser connecting over HTTPS to the AWS EC2 web server, then Django/Gunicorn and SQLite on persistent storage. Identify the encrypted object table, Django sessions, activity records and environment key. Avoid exposing configuration values.
2. **1:00–2:00 — Accounts.** Register with a synthetic email, sign out, sign back in and show the user's empty dashboard.
3. **2:00–3:15 — File storage.** Upload a synthetic file, point out its filename, size and date, then download it. Compare the bytes or show the encryption test. Avoid revealing secrets or private data.
4. **3:15–4:30 — Sharing and revocation.** Create a short-lived link. Open the full link in a signed-out window and download. Revoke it and repeat the request to show the generic denial. Download again as the owner to show the original remains available.
5. **4:30–5:30 — Ownership and activity.** Open the owner's private download URL in a second signed-in profile and show the denial. Show the owner activity page and the second account's empty activity.
6. **5:30–7:00 — Evidence and reviewer access.** Show the public AWS URL, reviewer registration and passing CI run. Point to the README and AWS deployment guide. Hide any still-valid share tokens in the published recording.

## Reflection outline for 2–3 pages

Use the notes as factual prompts and write the reflection in your own words.

### Page 1 — Changes and decisions

- Milestone 1 used Django username/password authentication and plaintext filesystem uploads. Milestone 2 added normalized email sign-in and preserved existing Django users, passwords and ownership.
- Compare the original file field with the separate encrypted object table. Discuss why transaction boundaries matter for upload, activity and deletion.
- Describe the scope of AES-GCM, nonce use, separate key configuration and what information remains in database metadata.
- Your notes: Which design decisions did you help make? What trade-offs mattered for the milestone?

### Page 2 — Testing and challenges

- Discuss positive and negative tests, including exact-byte recovery, the upload boundary, cross-account denial, deterministic expiration, ciphertext corruption and legacy migration.
- Discuss turning the prototype's stored path into a repeatable offline conversion. Explain why source files are retained until the operator verifies the upgrade.
- Explain how the browser submits the token without placing it in request URLs and how you tested the signed-out flow.
- Your notes: What was difficult? Which failures changed your understanding? What did you personally verify?

### Optional page 3 — Limitations and next steps

- Discuss the scope limits you consider most important, such as malware scanning, key rotation, email verification, and scalability beyond SQLite.
- Explain the differences between local review and the public AWS setup, including HTTPS, persistent storage, and secret configuration.
- Your notes: Draw your own conclusions, identify what you would do differently, and add the AI-use disclosure required by your course.

## Canvas checklist

- [ ] Submit the [repository on main](https://github.com/mrcqll/encryptfs/tree/main) and the [README](../README.md).
- [ ] Include the [public AWS URL](https://18-191-154-198.sslip.io/) and [reviewer registration page](https://18-191-154-198.sslip.io/register/).
- [ ] Include the [passing GitHub Actions run](https://github.com/mrcqll/encryptfs/actions/runs/48471888352) as verification evidence.
- [ ] Include the 5–8 minute demo recording.
- [ ] Complete and attach the 2–3 page reflection and the course-required AI-use disclosure.
- [ ] Confirm the separate project deadline in Canvas before submitting.

Peer feedback is separate. By December 15, review two classmates' projects, ask each classmate a substantive question, and respond to feedback on your project.
