# Runners: start, stop and watch every job from the site

Status: **approved 2026-12-30**.

**Why:** the jobs could only be started from a terminal and followed in its log. Their owner
wants to see each one, what it reads, how it is set and how it is going, and control it, in the
site that already holds every other task.

## Decided

- A "Runners" page in `curate`: a card per job with its target, status, settings, start and stop.
- **Settings changed there belong to the site.** They are remembered and used again, with a
  reset. The config file is never written, so terminal and cron runs don't change.
- **One run at a time**, others queue: every process has its own rate limiter, and two would
  hit the same sites twice as fast.
- **Repeats** are timed by the site; a job waiting for its next turn blocks nobody.
- **Stop** interrupts the job as Ctrl-C does and kills it after 10 seconds.
- **Closing the site stops its run**, even when the site crashes: nothing crawls unseen.
- After a run that changes saints or icons the site reads the database again.

## Approaches

1. **Start the existing commands as processes (chosen).** Same code as in a terminal; stopping
   one can't harm the site.
2. **Run them inside the site.** No processes, but a stuck job can't be stopped.
3. **A job service.** Survives the site, but is one more thing to run for one local user.

## How

`runners.py` has the jobs, their settings and the worker thread. Settings go to the process as
`--set KEY=JSON`, which works in a terminal too. Progress is read from the log lines. State and
the logs of the last 50 runs are in `build/runs`. Secrets are never among the settings shown.

Not included: runs started elsewhere, and `export` and `dataset`, which release data.
