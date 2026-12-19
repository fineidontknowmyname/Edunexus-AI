## Local development and release checks

Use the root `requirements.txt` or `backend/requirements.txt` for Python dependencies. The root file points to the backend source of truth. Install `backend/requirements-test.txt` for the tests. Use npm and `frontend/package-lock.json` for the frontend. The interface uses system font stacks so building the site does not require a font download.

- Point `DATABASE_URL` at a development PostgreSQL database with pgvector installed. Run `alembic -c backend/alembic.ini upgrade head` from the repository root before starting `uvicorn backend.main:app`.
- Run `npm ci`, `npm run lint` and `npm run build` from `frontend`.
- Check `/api/ping` for liveness and `/api/ready` for database, vector, local embedding model and configured in-process worker readiness. The provider field confirms configuration. It does not test provider latency or quota. A failed readiness probe returns 503. Use the response's `X-Request-ID` to correlate server errors.
- Syllabus scans return a job ID immediately after the archive and queue entry are saved. The original remains downloadable after failure. Retry an unindexed failed upload from its job using the saved original. A worker renews its claim during processing and publishes the document and job result in one transaction after checking the claim.
- `MAX_UPLOAD_MB` bounds each upload and the total bytes of a syllabus batch. `MAX_DOCUMENT_PAGES`, `MAX_IMAGE_PIXELS` and `MAX_EXTRACTED_CHARS` bound document work. Expensive OCR runs in the ingestion runner. Track large or slow inputs during rehearsal because these limits do not impose a hard execution deadline on third-party parsers.

Before deployment, back up the current schema and data. Restore into an isolated PostgreSQL instance with pgvector, verify document downloads and historical quiz results, and rehearse the migration and rollback there. Pause workers before switching schema revisions. The backoff column is additive at `phase27_ingestion_backoff`. A schema rollback removes that scheduling metadata, so stop the new workers before rolling it back.

Before a pilot, record the intended simultaneous learner count and acceptable latency and error rates. Exercise authenticated chat, quiz submission and uploads together in staging. Record response latency, failure rate, queue age, database connections and model usage. Phase 3 browser/accessibility and privacy checks also remain release prerequisites.

## Adaptive learning evidence

- Topic practice can resolve a misconception when the learner reports working without help and answers at least two distinct prompts absent from their recorded class history, with no misses on the topic in that attempt. The scored attempt is linked to the resolution. Self-reported assistance is recorded separately and cannot establish independent transfer.
- The class learning path schedules a recall check from the last successful assessed attempt using the existing review interval. The legacy score and latest quiz outcome drive production routing. Mastery v2 remains opt-in evidence for comparison while its thresholds are evaluated.
- Recommendation records track availability, successful practice starts, dismissal and observed results from the linked quiz. An observed score change alone cannot establish that a recommendation caused learning.
- Educators can review their class's unresolved misconceptions in Insights and record a rationale when clearing one. Earlier untracked decisions remain without attribution.
- Students can export their completed assessment scores, topic mastery estimates and recorded assistance for each enrolled class from Progress. The export keeps class materials, assessment answer keys and other learners' data private.
- Apply Alembic revisions through `phase26_adaptive_journey` before running the changed API. The migrations preserve existing records and leave missing evidence fields empty.

For an erasure request, the institution should first verify the requester and identify the records it controls. The operational checklist must cover account and session data, learning evidence, chat history, uploaded originals and their derived chunks, response caches, backups and any material sent to a model provider. Agree on handling of institutional assessment records and any backup expiry or provider retention before confirming erasure. The Progress export covers assessment evidence. Full account export and permanent erasure still need a verified workflow.

## Account and curriculum access

Signup offers Student and Educator. Educators need the code configured in `EDUCATOR_SIGNUP_CODE` in `backend/.env`. Use a random URL-safe value of at least 24 characters and share it privately with approved educators. Clear the setting and restart the backend to turn educator self-signup off. An authorized database operator can grant educator or admin access to an approved, verified active student using `python -m backend.scripts.provision_role USER_UUID educator` from the repository root. Use `admin` for an approved administrator. The operator workflow revokes existing refresh sessions and requires the user to sign in again.

Administrators land on `/admin/accounts` after sign-in. Use **Teachers** or **Students** to list and create accounts for that role. The form accepts an initial password and the server stores its hash. Users can change their password after signing in.

For a clean demo, configure a separate empty PostgreSQL database with pgvector and apply the Alembic migrations. Start EduNexus against that database, register the first account, then use its user ID with the `provision_role` command above to grant admin access. Sign in again and create the replacement accounts from the two views. The previous database can remain available until the replacement is verified. Classes, enrollments, uploads, and learning history require a separate migration if they need to carry over.

Class uploads use the class subject. An educator can attach learning materials to their own class. Publishing changes to a shared subject's curriculum requires subject ownership. Changing an item tied to an uploaded source also requires ownership of the source class.

New access tokens are bound to refresh sessions. Logout revokes the current session. Password changes revoke other refresh sessions and issue a new session. Previously issued access tokens without a session identifier retain their original expiration. New password hashes cover all UTF-8 bytes. Existing bcrypt hashes still verify passwords up to 72 UTF-8 bytes. Plan account recovery for legacy users whose passwords exceeded that limit before rolling out the change.

Use `backend/.env.test.example` to configure a disposable local test database. The Phase 1 tests require `EDUNEXUS_PHASE1_TEST_DATABASE_URL` for PostgreSQL integration coverage and create a fresh test schema. Before releasing, review existing educator/admin accounts and rotate any active credentials historically committed in test configuration.

To clone a repository from GitHub specifically, you will use the standard Git workflow.

A. Get the Repository URL from GitHub

1. Open your browser and navigate to the GitHub repository page.
2. Click the green Code button near the top right of the file list.
3. Select the Local tab.
4. Copy the URL under the HTTPS tab (it looks like https://github.com).
	• Note: If you have SSH keys set up, you can select the SSH tab instead.

B. Prepare Your Terminal or Command Prompt

1. Open Git Bash (Windows) or Terminal (Mac/Linux).
2. Move to the directory where you want to store the project using the change directory (cd) command:bash
   ## cd path/to/your/folder

C. Download the Repository

1. Type git clone and paste the URL you copied:bash
   ## git clone https://github.com
  
2. Press Enter. Git will download the files and the entire commit history into a new folder named after the repository.

D. Open the Project Folder

1. Move into the newly created folder to start working:bash
cd repository


## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
# or
bun dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit the file.

EduNexus uses system font stacks, so production builds do not download fonts.

## Learn More

To learn more about Next.js, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the Next.js GitHub repository](https://github.com/vercel/next.js) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new?utm_medium=default-template&filter=next.js&utm_source=create-next-app&utm_campaign=create-next-app-readme) from the creators of Next.js.

Check out our [Next.js deployment documentation](https://nextjs.org/docs/app/building-your-application/deploying) for more details.
