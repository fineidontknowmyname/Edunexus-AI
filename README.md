## Account and curriculum access

Public signup creates student accounts. An authorized database operator can grant educator or admin access to an approved, verified active student using `python -m backend.scripts.provision_role USER_UUID educator` from the repository root. Record the approval and check the configured database before running it. Use `admin` for an approved administrator. The operator workflow revokes existing refresh sessions and requires the user to sign in again.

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

This project uses [`next/font`](https://nextjs.org/docs/app/building-your-application/optimizing/fonts) to automatically optimize and load [Geist](https://vercel.com/font), a new font family for Vercel.

## Learn More

To learn more about Next.js, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the Next.js GitHub repository](https://github.com/vercel/next.js) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new?utm_medium=default-template&filter=next.js&utm_source=create-next-app&utm_campaign=create-next-app-readme) from the creators of Next.js.

Check out our [Next.js deployment documentation](https://nextjs.org/docs/app/building-your-application/deploying) for more details.
