# Test guide and report: the StoreForward HTTP gate (MVP plan Y3.7)

**Status:** Test procedure and short-run report for the StoreForward MVP
plan Phase Y3.7, 2026-12-18.

**Summary.** The Y3 changes move the send logic of the SegmentStoreForward
Actor into `StoreForwardSender`, and change the HTTP answer from `ok` to
`okay`. This gate checks that the HTTP configuration of the edge and
server Actors (`store_state: both`) still works as before. The short runs
pass. The Y3 branch and the baseline (`master` `5247dca`, before Y3)
give the same result. Every file arrives once, with the same SHA-256,
through link, server and edge faults. The run of several hours is the
next step, and it is for the operator (section 3).

| Run | Version | Files | Faults | Result | Transfer rate |
|---|---|---|---|---|---|
| Rate, 30 files of 20 MB, 3 times | Y3 branch | 90 | none | All consumed | 8.5 MB/s (70.5 s to 70.9 s) |
| Rate, 30 files of 20 MB, 3 times | baseline | 90 | none | All consumed | 8.4 MB/s to 8.5 MB/s (70.7 s to 71.1 s) |
| Soak, 20 min, a 20 MB file each 10 s | Y3 branch | 129 (2.58 GB) | 10 | 5 of 5 checks pass, 8 order inversions | 31.4 MB/s (10 files) |
| Soak, 20 min, a 20 MB file each 10 s | baseline | 129 (2.58 GB) | 10 | 5 of 5 checks pass, 8 order inversions | 31.4 MB/s (10 files) |

## 1. What the harness does

`src/aiko_services/tests/chaos/store_forward_http_gate.py` starts an edge
and a server SegmentStoreForward Actor from one Aiko Services source tree
(`--src`). The edge sends to the server through
`network_chaos_monkey.py`. A consumer moves each file from the server
inbox, as a reader does. The process MQTT connection points at a closed
port, so no MQTT server is necessary.

1. **Rate.** `--burst` files are written at once, with no fault. The time
   until the last file is consumed gives the transfer rate.
2. **Soak.** One file each `--period` seconds for `--duration` seconds.
   Each `--fault_period` seconds, the next fault of the cycle:
   `link_hardfail` (the proxy stops for 30 s), `link_drop` (the proxy
   kills connections mid-flow for 60 s), `server_kill` (SIGKILL, restart
   after 5 s) and `edge_kill` (SIGKILL, restart after 5 s).
3. **Drain.** No new files and no faults, until each file is consumed.

The checks: each file consumed, no file consumed twice, no unknown file,
the same SHA-256, and an empty edge outbox. The exit status is 0 when
each check passes. `ROOT/result.json` has the result, and `ROOT/logs/`
has the log of each process.

## 2. Findings of the short runs

1. **No regression.** The two versions give the same transfer rate and
   the same result, run for run.
2. **Order inversions (both versions).** With `store_state: both`, the
   edge sends several segments at the same time, so a later name can
   arrive first: 8 of 129 files in each soak. A reader that needs order
   uses the inbox order of `ReadStoreForward`. With `producer` and
   `ordered` (the MQTT transport), one segment is in flight and order is
   kept.
3. **A backlog of more than 16 files waits 60 s (both versions).** The
   edge queues every waiting file at once. The HTTP client has a job
   queue of 16 (`JOB_QUEUE_SIZE`). Each file above that gets
   `rejected_busy` and the 60 s back-off. Thus 10 files take 6 s, but 30
   files take 71 s. No file is lost. After a long outage, this delays the
   backlog. A fix (queue only as many files as the job queue has space
   for) is a change of the Actor. The lead decided (2026-12-18) that it
   is not in the MVP: the farm checks each CSV file every 5 minutes, so a
   large backlog is not probable.

## 3. The run of several hours (operator)

**Requirements:** Python 3.12 with Aiko Services and its test
dependencies, and two Aiko Services source trees: the Y3 branch and the
baseline. The baseline is the last Aiko Services `master` commit before
the Y3 merge, `5247dca` (lead, 2026-12-18: C.O.S runs the latest
`master`). Free disk space: about 30 GB for each run of 4 hours, in `ROOT`, because
the edge keeps each sent file in `.sent/` (the default `sent_max_age` 0).

1. Make the baseline tree:

   ```bash
   git -C ~/projects/aiko_services worktree add --detach ~/projects/aiko_services/.claude/worktrees/storeforward-baseline 5247dca
   ```

2. Run the Y3 branch for 4 hours, in its own terminal:

   ```bash
   cd ~/projects/aiko_services/.claude/worktrees/storeforward-mvp-y3
   ```

   ```bash
   python src/aiko_services/tests/chaos/store_forward_http_gate.py --src $PWD/src --root /tmp/gate_branch --size 20000000 --burst 30 --duration 14400 --period 10 --fault_period 300 2>&1 | tee /tmp/gate_branch.txt
   ```

3. Run the baseline the same way, in a second terminal. The two runs can
   be at the same time. To compare the transfer rates, run the `--duration
   0 --faults ""` command of step 4 one version at a time:

   ```bash
   python ~/projects/aiko_services/.claude/worktrees/storeforward-mvp-y3/src/aiko_services/tests/chaos/store_forward_http_gate.py --src ~/projects/aiko_services/.claude/worktrees/storeforward-baseline/src --root /tmp/gate_baseline --size 20000000 --burst 30 --duration 14400 --period 10 --fault_period 300 2>&1 | tee /tmp/gate_baseline.txt
   ```

4. Transfer rate only, with no faults:

   ```bash
   python src/aiko_services/tests/chaos/store_forward_http_gate.py --src $PWD/src --root /tmp/gate_rate --size 20000000 --burst 30 --duration 0 --faults ""
   ```

**Expected result:** for each version, 5 PASS lines and exit status 0.
The two `result.json` files give the same `files` count and `faults`
count, `duplicates` and `missing` are empty, and `rate_MB_s` differs by
less than 10 %. A `FAIL` line, or a difference in the rate, stops the C.O.S
update: send `ROOT/result.json` and `ROOT/logs/` to the developer.
