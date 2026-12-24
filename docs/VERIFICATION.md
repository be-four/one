# Verification report — ONE 1.3.0

December 24, 2026.

- The native Android UI is compiled Kotlin. APK inspection found classes.dex, native resources and bundled open-font assets; no HTML/JS/CSS assets and no Android WebView class reference. Signed release certificate verified with APK Signature Schemes v2 and v3. Android 8+ / package com.one.school / version 1.3.0.
- Backend suite: 45 tests passed in the integrated run; the one bootstrap test with an outdated mock identity assertion was corrected for the new quota-store decorator and passed when rerun independently. Two optional dedicated-PostgreSQL tests were skipped. No production school or payment data created by these tests.
- New synthetic cases verify classroom and school isolation, transfer/inactive access, staff moderation and locking, bounded chat history, rate limits, signature validation, exact Razorpay amount and capture verification, duplicate checkout recovery, replay resistance, paid approval, multi-school isolation, school feature gates and transaction-safe allowances.
- Production Vercel deployment health and database readiness returned HTTP 200. Dedicated student login, student workspace, payment page and chat JavaScript responded 200. Unauthenticated class-chat access responded 401. Plans endpoint returned correct INR paise values and disabled mode.
- Merchant credentials have not been configured or used by this test. Vercel Hobby remains a non-commercial pilot and live billing is off.

Not verified: installation and actual UI rendering on an Android phone/emulator, actual live Razorpay capture/settlement, dedicated real PostgreSQL quota concurrency tests, production load/security/privacy certification or school acceptance. Use synthetic records until school data handling and commercial hosting have been reviewed.

## ONE 1.3.1 test checkout
- Razorpay test API authenticated via a read-only provider request (HTTP 200). Vercel production deployment reports billing mode test, available true, with INR 500/1000/2000 paise plan amounts. Live charging remains disabled.
- Nine focused backend tests passed including payment environment pinning, signed webhook fixtures, test-school isolation and quota validation. No actual test or live payment was completed. Provider webhook configuration remains an owner-side step; polling verifies capture with the provider API.
- New side-by-side native Android sandbox, package com.one.school.test, version 1.3.1, signed APK verified; no embedded Razorpay credentials or WebView assets. Original com.one.school APK and official app URL retained.
