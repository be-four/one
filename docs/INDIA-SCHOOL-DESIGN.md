# Indian school management research & design

ONE is designed as a school-managed operations system, not an official government or board portal.

## School workflows
The [CBSE affiliation bye-laws](https://www.cbse.gov.in/cbsenew/aff-bye-laws.html) describe admissions, timetables, duty allocation, school assessments, and attendance record maintenance. These patterns shaped independent principal, teacher and exam workflows. CBSE-specific attendance requirements must not be blindly applied to every school. The school chooses its board and academic year, and reviews the rules applicable to its own grades.

The Ministry of Education's [UDISE+ portal](https://www.udiseplus.gov.in/) separates school profile, teacher and student data. ONE stores relevant school/class/teacher/learner records; a UDISE code is optional metadata and does not verify affiliation. School registration requires platform-admin approval and must be verified by the operator through official channels such as [Know Your School](https://kys.udiseplus.gov.in/). ONE does not submit to UDISE+ or use government portal credentials.

The government's [Samagra Shiksha implementation guidance](https://samagra.education.gov.in/docs/ss_implementation.pdf) emphasizes comprehensive reporting and parent-teacher interaction. ONE's internal results, attendance, assignments, notices and parent appointments support that direction. Result grading remains configurable rather than inaccurately claiming CBSE or Maharashtra Board certification.

## Privacy and safeguarding
School data contains minors' personal information. The [Digital Personal Data Protection Act 2023](https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf) and [Digital Personal Data Protection Rules 2025](https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf) contain requirements concerning notice, safeguarding, children's data and parental consent, subject to statutory conditions, exceptions and phased commencement. A school must obtain qualified, current guidance on applicability. Do not use a simple consent checkbox as proof of legal compliance.

Design defaults:
- Record only useful educational and contact data, with scoped access. No Aadhaar, biometrics, ad trackers, identity profiling, or public student records.
- School principal manages staff roles and verifies guardian/student identity before issuing accounts.
- Private individual exam results and fee/payment history are not publicly searchable. Publishing means releasing to authenticated recipients, never creating a public leaderboard.
- Use school-approved video providers with waiting rooms and appropriate account controls. Never expose private parent-meeting join links to the whole school.
- Staff should verify record accuracy, use explicit corrections, protect assessment integrity, resolve grievances, and set retention/access-request procedures before live use.
- Never accept real student data in a test or demo environment.

## Deployment region
Mumbai (ap-south-1) is the recommended initial region for an Indian school when services and account plan support it. Data residency and cross-border processing require a school-specific assessment; region selection alone does not establish compliance.
