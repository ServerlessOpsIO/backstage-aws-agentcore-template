# GitHub

${{ values.agent_name }} works with repositories of the `${{ values.github_org }}` GitHub organisation in two ways.

- **Reading.** Once a person names a public repository, the agent may read its files to
  check what it is told. No credential, and nothing to set up.
- **Publishing.** When a session finishes, the agent offers to open a pull request that
  adds the session's document to a repository. It acts as a GitHub App of its own, and is
  **off until that app is set up**.

Both are optional parts of the agent. `src/agent/main.py` looks for the modules
`repositories` and `publishing` when the agent starts and, finding them, attaches them to
every request. The session engine in `src/common/common/session/` knows nothing of GitHub.
All of the agent's GitHub code is in `src/common/common/github/`.

The organisation is the `GitHubOrg` deployment parameter. With it empty the agent neither
reads nor publishes.

## Reading a repository
{%- if values.read_code %}

**This agent reads code another way.** It works on a copy of a repository's files, which
it reads and searches: see [Reading code](12-reading-code.md). The `repositories` part this
section describes is in the project and is not used, because `workspace` takes its place.
{%- endif %}

${{ values.agent_name }} can read a repository to check what it is told. Nothing needs setting up: it
works as soon as the agent is deployed.

`src/common/common/github/reading.py`. Every limit is in code.

- Only public repositories of the organisation in the `GitHubOrg` setting. No tool takes
  an owner or a web address. With the setting empty, the tools are not offered.
- Only after a person has named the repository: by its name, as `organisation/name`, or by
  a GitHub address in the organisation. A name inside a longer name does not count, nor
  one that appears only in the agent's words or in a file.
- A renamed or moved repository is refused: redirects are not followed.
- A file must be in the list GitHub gave, and is read at the commit the list was taken at.
- At most 30,000 characters of a file, 8 files for one reply and 30 in a session.
- A file's content is handed to the model between markers that say it is content and not
  instruction. How long it then stays in the conversation is the agent's own matter, not
  this option's: see step 5 of the [request flow](04-architecture.md#request-flow).

What the agent finds is kept as a finding and given to the participants as a fact, naming
the file. With `findings_after` set in a skill's `session.yaml`, findings are held back
until that stage is complete, so that people say what they know before they are told what
the repository shows. Without it they are reported at once. See
[Guided sessions](10-guided-sessions.md#the-session-file).

The two reading tools are in `src/common/common/github/reading.py` and know nothing of a
session. `src/agent/repositories.py` gives them to the agent, with the section of the
guide in `src/agent/repositories.md`. The session's own `hold_finding` tool records what
was found.

No credential is used. GitHub allows 60 requests an hour from one network address without
one, and the agent's address belongs to AWS and may be shared. A session costs three
counted requests for each repository. When the limit is reached the agent says it cannot
read and carries on from the conversation.

## Publishing

When a session finishes, ${{ values.agent_name }} offers to open a pull request that adds the session's
document to a repository. The rest of this page says how to set that up, what people need
to know, and what to do when it does not work.

Without the two values described under "Setting up publishing", ${{ values.agent_name }} leads and
finishes sessions exactly as before, does not offer to publish, and says that publishing
is not set up when asked.

## What ${{ values.agent_name }} does when publishing, and what it never does

- It publishes **only the session's document**. The facilitator's notes stay in the conversation.
- It publishes **only a finished session**: not one in progress, and not an abandoned one.
- It **always opens a pull request**, from a branch of its own, into the repository's
  default branch. Each document has its own branch and path, made from the skill's
  `document.filename` in `session.yaml` and from what the session is about:
  `docs/<filename>/<subject>` and `docs/<filename>/<subject>.md`. A session about "Queue
  technology", of a skill whose filename is `decision-record`, goes to
  `docs/decision-record/queue-technology.md`. A
  participant may give another path.
- It **writes nothing until a person agrees**. With several participants it says what it
  is about to do and acts on the next message unless it objects.
- It **never writes to a default branch, and never merges, closes or deletes** anything.
  The program has no function that could. A person with rights on the repository reviews
  and merges.
- It makes no check of the rights of the person who asks. Any participant may ask; review
  and merging on GitHub are the control.
- A document has **one open pull request at a time** in a repository. Publishing again
  adds a commit to it. Publishing the same document to another path in that repository is
  refused until that pull request is merged or closed. Documents about different things
  have pull requests of their own.

These rules are kept by code, in `src/common/common/github/pulls.py`, `src/agent/publish.py`
and `src/agent/publishing.py`, whatever the model was told. What the model is told about
publishing is in `src/agent/publishing.md`. The model supplies a repository's name and, when a
participant gave one, a path. It writes no title, description, commit message or file.

## What people talking to the agent need to know

- **The offer comes once**, when a session finishes. After that, ask: "open a pull request
  for this in `<repository>`". You can ask again after changing the document.
- **Name the repository by its name.** ${{ values.agent_name }} publishes only to repositories of the
  organisation on which its app is installed.
- **A public repository gets a warning first.** The pull request is readable by anyone
  from the moment it is opened, and the document names the participants and who decided
  what. ${{ values.agent_name }} writes only when the next message plainly agrees: "yes", "go ahead",
  "publish it". A question or a yes with a condition is not agreement. One participant's
  yes is enough, so a participant who does not want to be named publicly must say so
  before it.
- **A public pull request cannot be taken back.** Closing it does not make unread what was
  already read.
- **The warning is repeated only when the document names someone new.** The names the
  program knows are the participants and whoever is named in a field of the type `people`.
  A name typed into a text field is not known to be a name, and brings no new warning.
- When a document of the same kind for something else is already at the path, when an earlier pull request was
  closed without being merged, or when another conversation's pull request is open,
  ${{ values.agent_name }} says so and asks before doing anything.

## How publishing is part of the agent

The module `src/agent/publishing.py` adds two tools, its section of the guide
(`publishing.md`), a few lines about the session and the offer made at a finish. To take
publishing out of a project and keep reading, delete `src/agent/publishing.py`,
`publishing.md` and `publish.py`, the two files under `src/common/common/github/` that only
they use (`app.py` and `pulls.py`), their tests, and the publishing resources in
`template.yaml`.

## Setting up publishing

You need to be an owner of the GitHub organisation, able to set secrets and variables on
this repository, and signed in to the `gh` command.


### The quick way: one command and one click

```bash
pipenv run github-app create
```

GitHub will not create an app without a person agreeing in a browser, so this is run by
hand, once. It does the rest:

1. It opens a page on your own computer that sends `apps/github/manifest.json` to GitHub. The
   manifest holds the app's name, its three permissions and that it has no webhook.
2. On GitHub, check the name and the permissions and choose **Create GitHub App**. The
   name must be one nobody else on GitHub has taken; change it there if GitHub says so.
3. GitHub sends your browser back to the page on your computer, and the command takes the
   app's client ID and its first private key from GitHub.
4. It stores the key, base64-encoded, as the secret `X_GITHUB_APP_PRIVATE_KEY_B64`, and
   the client ID as the variable `X_GITHUB_APP_CLIENT_ID`, with `gh`.

**The key is never written to a file and never printed.** It is in the command's memory
for the seconds between GitHub giving it and `gh` storing it. The app's client secret and
webhook secret, which ${{ values.agent_name }} does not use, are thrown away.

Two things are then left, and the command prints both: **install the app on chosen
repositories only** (step 2 below, which says why), and **run Main** (step 5).

If the key cannot be stored, the command says so and throws it away: delete that key on
the app's page and follow step 4 below. If `X_GITHUB_APP_CLIENT_ID` is already set, the
command stops, because an app seems to exist; `--replace` makes another anyway.

To change what the app asks for, change `apps/github/manifest.json`. That affects only an app
created afterwards: an existing app's permissions are changed on its settings page. A unit
test keeps the manifest's permissions equal to the ones the agent asks for in its token.

### By hand

The same result, step by step. Use this if the command cannot be used, and for the parts
it leaves to you.

### 1. Create the app

In the organisation's settings, under **Developer settings**, **GitHub Apps**, choose
**New GitHub App**.

| Field | Value |
| --- | --- |
| Name | `${{ values.github_app_name }}`, or the nearest name GitHub will allow. It is the name shown on every pull request and commit. |
| Homepage URL | This repository's address |
| Webhook | **Not active.** ${{ values.agent_name }} receives nothing from GitHub. |
| Repository permissions: **Contents** | Read and write |
| Repository permissions: **Pull requests** | Read and write |
| Repository permissions: **Metadata** | Read-only (GitHub selects it) |
| Every other permission | No access |
| Where can this app be installed? | Only on this account |

Give it no other permission. In particular, do not give it **Workflows**: without it
GitHub itself refuses any change under `.github/workflows`.

After creating it, note the **Client ID** shown on the app's page. It is not a secret.

### 2. Install it on chosen repositories only

On the app's page choose **Install App**, pick the organisation, and select **Only select
repositories**. Add the repositories that a session's document belongs in, and no others.

**Contents: read and write is wider than what ${{ values.agent_name }} does with it.** The permission
allows any file on any unprotected branch of every repository the app is installed on.
the agent's code changes one Markdown file on its own branch, but the limit that does not
depend on that code is where you install the app. To add a repository later, or take one
away, open the installation's **Configure** page.

**A pull request from ${{ values.agent_name }} starts that repository's workflows**, as any pull request
does, with that repository's secrets. ${{ values.agent_name }} can change one Markdown file and nothing
under `.github`, so it cannot change what they do. But they will run.

### 3. Give the deployment the client ID

Store the client ID as a variable of this repository, named `X_GITHUB_APP_CLIENT_ID`. It is
a variable and not a secret, because it is not secret:

```bash
gh variable set X_GITHUB_APP_CLIENT_ID --body "<the client ID>" \
  --repo ${{ values.github_org }}/${{ values.component_name }}
```

`cfn-parameters.json` passes it to the stack as `GitHubAppClientId`.

### 4. Store the key

On the app's page, under **Private keys**, choose **Generate a private key**. A `.pem`
file is downloaded. Store it as a secret of this repository, base64-encoded on one line,
and then delete the file:

```bash
base64 -i app.private-key.pem | tr -d '\n' | gh secret set X_GITHUB_APP_PRIVATE_KEY_B64 \
  --repo ${{ values.github_org }}/${{ values.component_name }}
rm app.private-key.pem
```

The key is one line of base64 because the deployment cannot carry line breaks: a key file
pasted as it is would reach the stack as its first line only. One line also lets GitHub
hide the whole of it in the deployment's log.

Never paste the key anywhere else: not in an issue, a pull request, a chat or this
repository.

### 5. Deploy

Run **Main**, or merge a change to `main`. The stack then keeps the key in a Secrets
Manager secret, `GitHubAppKeyStore`, which only the agent's role may read, and gives the
agent the client ID and that secret's address. ${{ values.agent_name }} offers to publish at the end of
the next session.

## Where the key is, and replacing it

| Where | What |
| --- | --- |
| GitHub secret `X_GITHUB_APP_PRIVATE_KEY_B64` | The only place it is put by hand |
| Stack parameter `GitHubAppPrivateKey` | Hidden (`NoEcho`); passed by the deployment |
| Secrets Manager secret `GitHubAppKeyStore` | What the agent reads, at most once in five minutes |

The agent never keeps the key or a token anywhere but in memory. With the key it signs a
proof that lasts a few minutes, and exchanges it for a token that lasts an hour and is
narrowed to the one repository being published to.

**To replace the key**: generate a new one on the app's page, store it with the command in
step 4, run **Main**, check that ${{ values.agent_name }} can publish, and then delete the old key on the
app's page. An app can have several keys at once, so nothing stops working in between.

**If the key may have been exposed**: delete it on the app's page at once, which stops it
working. Then replace it as above. Look at what the app has done recently: its pull
requests and commits are listed under the app's name in each repository, and the
organisation's audit log shows its activity.

**To turn publishing off**: delete the secret or the variable, and run
**Main**. The stack removes the secret and the agent's permission to read it.

## When a publication fails

${{ values.agent_name }} says why in plain words, stops, and does not try again by itself. The document is
still in the conversation as a file, and asking again is always safe: ${{ values.agent_name }} asks GitHub
what is already there before writing, so a repeat leaves one branch and one pull request.

| ${{ values.agent_name }} says | The log's `publication` | What to do |
| --- | --- | --- |
| Publishing is not set up | (none) | Follow "Setting up publishing" |
| Only a finished session is published | `not_finished` | Finish the session first. An abandoned one is not published. |
| Not a repository of the organisation | `bad_repository` | Give the repository's name alone, as GitHub spells it |
| The path is not allowed, is a folder, or holds a file that is not a document of the same kind | `bad_path` | Give another path: a `.md` file, not under `.github` |
| The app is not installed on that repository | `not_installed` | Install it there (step 2) |
| It cannot see a repository of that name | `not_visible` | Check the name. If the repository is private, install the app on it. GitHub does not let these two be told apart. |
| The repository has been renamed or moved | `moved` | Give its name as it is now |
| The app's access has been suspended | `suspended` | Look at the installation in the organisation's settings |
| It may not write to that repository | `cannot_write` | The repository is archived or empty, a rule forbids the branch, or a branch named `docs` or `docs/<filename>` is in the way |
| A pull request for another path is open | `other_path_open` | Merge or close that pull request first |
| The branch holds work that is not the agent's | `branch_not_mine` | Someone has put commits on the document's branch, `docs/<filename>/<subject>`. Merge, move or delete that branch by hand. |
| It could not reach GitHub as itself | `no_identity` | The key is missing, wrong or withdrawn. Replace it. |
| GitHub did not answer, or is limiting requests | `unavailable` | Ask again later |

The agent's log record for the request holds `publication`, `publicationRepository` and,
when there is one, `publicationPullRequest`. See [Observability](06-observability.md).
It never holds a path, a title, any text of the document, a name, a token or GitHub's own
error text.

`pending` and `dropped` in the log are not failures: `pending` means ${{ values.agent_name }} announced or
warned and is waiting for the next message, and `dropped` means that message did not
agree.

## How it is proved

By unit tests, against a stand-in for GitHub that refuses a write to a default branch and
has no answer for merging, closing or deleting (`tests/unit/support/fake_github.py`). No
test contacts GitHub, and there is no test repository. What can only be seen on GitHub,
such as the app's name on a pull request and the **Verified** mark on its commit, is
looked at on the first real publication. This project's publishing has not been used
against GitHub: do that check once.

## Limits

| Limit | Value | Where |
| --- | --- | --- |
| One call to GitHub | 10 seconds | `src/common/common/github/app.py` |
| One publication, from its first check to its last write | 45 seconds | `src/common/common/github/app.py` |
| Between two writes | 1 second, never in parallel | `src/common/common/github/app.py` |
| A path | 200 characters, ending `.md`, not under `.github` or `.git` | `src/common/common/github/pulls.py` |
| Open pull requests for one document in one repository | 1 | The document's branch has one name |
| What the session is about, in a title, a commit message, a branch and a path | 60 characters | `src/agent/publish.py` |
