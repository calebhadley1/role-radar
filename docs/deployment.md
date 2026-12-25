# Running daily on Fly.io

One [scheduled machine](https://fly.io/docs/machines/flyctl/fly-machine-run/) starts about once a day, does `role-radar run`, and stops. The database is on a volume. Commands are for macOS or Linux, run from the repository root.

At December 2026 prices this costs about $1 a month, mostly the volume, which is within Fly's $5 of free monthly usage. Claude is billed separately.

## Set up

1. Install the [Fly CLI](https://fly.io/docs/flyctl/install/), run `fly auth login`, and add a card to get the free usage.
2. Create a separate Anthropic API key for this, with a spending limit.
3. Pick a name nobody else on Fly has used. The commands below read it from `FLY_APP`:

   ```bash
   export FLY_APP=your-app-name
   ```

   ```bash
   fly apps create "$FLY_APP"
   ```

4. Save the settings as secrets. Reading them from standard input keeps them out of your shell history. For the API key, copy it first (`pbpaste` is macOS only):

   ```bash
   pbpaste | tr -d '\n' | fly secrets set --stage ANTHROPIC_API_KEY=-
   ```

   ```bash
   sed -n 's/^DISCORD_WEBHOOK_URL=//p' .env | tr -d '\n' | fly secrets set --stage DISCORD_WEBHOOK_URL=-
   ```

   Files have to be Base64:

   ```bash
   base64 < private/companies.yaml | tr -d '\n' | fly secrets set --stage COMPANIES_YAML=-
   ```

   ```bash
   base64 < private/criteria.yaml | tr -d '\n' | fly secrets set --stage CRITERIA_YAML=-
   ```

5. Create the volume. `iad` is in Virginia; `fly platform regions` lists the others.

   ```bash
   fly volumes create role_radar_data --size 5 --region iad
   ```

6. Create the machine. **This also starts the first run**, which judges every recent job and announces every match.

   ```bash
   fly machine run . \
     --name daily \
     --region iad \
     --schedule daily \
     --restart no \
     --vm-size shared-cpu-1x \
     --vm-memory 1024 \
     --volume role_radar_data:/app/data \
     --file-secret /app/private/companies.yaml=COMPANIES_YAML \
     --file-secret /app/private/criteria.yaml=CRITERIA_YAML
   ```

   Keep `--restart no`. Otherwise Fly repeats a run that ends with any failure, such as one missing board.

7. Follow it with `fly logs`. It ends with a status message in Discord.

Then stop running role-radar anywhere else. Two copies pay for the same evaluations and announce the same matches.

## Is it working?

Every run ends with one Discord message, even when nothing matched or a config file is invalid:

> Run finished: 412 new jobs, 9 evaluated, 2 sent. Problems: 1 board had problems (ashby/example).

**No message for a day means the run did not finish.** Nothing else will tell you, because Fly does not send alerts. The machine may not have started, the webhook URL may be missing or wrong, it may have run out of memory, or it could not reach Discord. Start with:

- `fly machine list` for the machine's ID and state, and `fly machine status <id>` for its recent starts and exits.
- **Search logs in Grafana** in the Fly dashboard, which keeps 7 days.

## Change something

Fly's `secrets` commands do not update a machine made with `fly machine run`, and `fly deploy` does not manage it. Use `fly machine update` with the ID from `fly machine list`. It keeps every setting you do not pass.

| To | Do |
|---|---|
| Change companies, criteria or a key | Set the secret again as in step 4. The next run should use it |
| Install a new version | `fly machine update <id> --dockerfile Dockerfile --skip-start` |
| Run now | `fly machine update <id> --yes`, which starts the machine when it is done |
| Pause | `fly machine destroy <id>`. The volume stays, and step 6 starts again |
| Remove everything, including the database | `fly apps destroy "$FLY_APP"` |

## The volume

The first run stores about 600 MB, and the database should grow by 2 to 3 GB a year. Check it now and then in the Fly dashboard. `fly volumes extend <id> --size <GB>` makes it larger.

Fly keeps daily snapshots for 5 days. To [restore one](https://fly.io/docs/volumes/snapshots/), create a new volume from it, destroy the machine, and repeat step 6 with the new volume's ID in place of `role_radar_data`. Starting with an empty volume works too, but judges recent jobs and announces matches again.
