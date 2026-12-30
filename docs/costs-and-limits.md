# What it can cost

What happens per service when a limit is reached, by an attack or a mistake in a loop. Check this again for a new service or another plan. Checked on 30 December 2026.

| Service | Plan | At the limit |
| --- | --- | --- |
| Render: web, worker, database | Fixed price per month each | The price stays the same: `render.yaml` sets no autoscaling |
| Render: outbound traffic | 5 GB per month on the Hobby plan | **Goes on, and each extra GB is billed** ($0.15) once a payment method is linked. Render does not bill traffic from a DDoS attack |
| Render: build minutes | 500 per month on the Hobby plan | Billed, unless a monthly spend limit is set in the dashboard |

Not checked, because it is only visible in the accounts: which plan the Render workspace and Sentry have, and whether a spend limit for build minutes is set.

Sources: [bandwidth](https://render.com/docs/outbound-bandwidth), [plans](https://render.com/docs/new-workspace-plans), [billing](https://render.com/docs/faq).

## What stops a loop in our own code

- One job at a time per user (`UserJobLock`).
- A job is stopped after 15 minutes and does not start again by itself (`Q_CLUSTER`: `timeout`, `max_attempts`).
- Requests to Discogs and the BPM sources have a timeout and a fixed maximum of attempts.
- Feedback is at most 4,000 characters and is deleted after 90 days.
