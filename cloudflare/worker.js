// Starts the daily GitHub Actions run on time. GitHub's own cron has been hours
// late (or silent) for this repo; a workflow_dispatch starts within seconds.
//
// The workflow runs in "scheduled" mode, so the bot still posts at most once per
// local day and never before scheduled_run_earliest_local_time (config.yaml).
// That's what makes the two cron triggers in wrangler.toml safe.

export default {
  async scheduled(controller, env, ctx) {
    const url = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${env.WORKFLOW_FILE}/dispatches`;
    const res = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "kitsap-events-dispatcher",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        ref: env.GIT_REF || "main",
        inputs: { scheduled: "true", dry_run: env.DRY_RUN === "true" ? "true" : "false" },
      }),
    });
    // GitHub answers 204 No Content on success. Throwing marks the invocation
    // as failed in the Cloudflare dashboard (Workers > this worker > Logs).
    if (res.status !== 204) {
      throw new Error(`GitHub dispatch failed (${controller.cron}): ${res.status} ${await res.text()}`);
    }
    console.log(`Dispatched ${env.WORKFLOW_FILE} for cron ${controller.cron}`);
  },
};
