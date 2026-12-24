# ONE School Test for Android · 1.4.0

A side-by-side native Kotlin Android sandbox application with platform widgets and native drawing, not a WebView. The fixed HTTPS backend is the ONE school pilot on Vercel. All eligibility, school, class, role and record permissions are enforced by FastAPI.

- Application ID com.one.school.test; installs alongside com.one.school. Android 8.0+; universal APK with no architecture-specific native binaries.
- Independent native student login and dashboard, school/principal/staff portals, attendance, assessments, native timed exams, moderated class chats, official school notices, library, fees, receipt and CSV/PDF reporting.
- Inter and Manrope fonts, charcoal dark design, accessible native controls, no HTML bundled or rendered.
- Session cookies are in process memory, never stored in preferences. No admin password, service token or database credentials are embedded. Cleartext and Android backup are disabled; screenshots of private school data are blocked.
- This is a personal synthetic-data pilot. No live school records until privacy, security, guardian verification and backup review.
- School registration payment uses server-verified Razorpay hosted checkout in the external browser; all learners and staff are included in the institution plan. On Vercel Hobby live payments are disabled.

## Build
Android Studio or Gradle 8.9 with installed Android SDK 35 and Java 17+. Run `gradle :app:assembleRelease`. Sign the release with your institution's protected release key. Never commit the signing key.

`build-local.sh` supports the equivalent direct Kotlin/JVM compiler + Android aapt2/D8 pipeline when the Gradle plugin repositories cannot be reached. Supply the SDK path and Kotlin compiler distribution lib directory, plus a separately managed signing key. The build contains no backend secret.

## API
The app uses the same server and data as the web portal: https://one-school-pi.vercel.app/
Sign in with an account issued by the school or platform administrator. The first sign-in with a temporary password requires a password change. Class chat is school- and class-scoped, no public rooms, DMs or files; staff can hide messages and lock rooms.

This separate test build includes explicit test school registration and recovery, with server-checked payment mode. It does not contain merchant credentials and never activates live checkout through the test flow. The existing stable ONE School app keeps its original package and signing identity.
