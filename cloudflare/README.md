# Daily trigger (Cloudflare Worker)

GitHub's scheduled workflows have been hours late or skipped entirely for this
repo. This Worker calls GitHub's `workflow_dispatch` API at 15:00 and 16:00 UTC
(8:00 AM Pacific year-round on one of them), which starts the run within seconds.
The bot's once-per-day gate makes the other trigger, and any late GitHub cron, skip.

## Setup

1. **GitHub token.** GitHub > Settings > Developer settings > Fine-grained tokens >
   Generate new token. Repository access: only this repo. Permissions:
   **Actions: Read and write** (nothing else). Note the expiry date and set a reminder.
2. **Log in to Cloudflare** (free account): `npx wrangler login`
3. **Store the token:** `npx wrangler secret put GITHUB_TOKEN` (paste it when asked)
4. **Deploy:** `npx wrangler deploy`

Run the `npx wrangler` commands from this `cloudflare/` folder.

## Testing

Create `cloudflare/.dev.vars` (gitignored) with:

```
GITHUB_TOKEN=github_pat_...
DRY_RUN=true
```

Then run `npx wrangler dev --test-scheduled` and, in another terminal,
`curl "http://localhost:8787/__scheduled?cron=0+16+*+*+*"`. A dry run should
appear in the repo's Actions tab within a few seconds.

## When it stops working

Usually the token expired. The Worker's failed invocations show in the Cloudflare
dashboard under Workers > kitsap-events-dispatcher > Logs. Make a new token and
repeat step 3.
