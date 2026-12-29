# Playbook E8: Recorder metrics

**Status:** Waits for the project lead's approval. **Model:** Sonnet 5.6.
**Review:** Opus 5.6. **Needs:** E3, E7. Read
[the common steps](playbook_common.md) first.

**Result.** The Recorder publishes its rates, delays, losses and resource usage
as shared variables, each `metrics_period`. The names are in section 6.1 of the
[record form](record_form.md).

## 1. Statements to make sure of first

| Statement | Where |
|---|---|
| The Recorder publishes `metrics.records` for each record | `main/recorder.py`, `recorder_handler()` |
| No file `main/utilities/metrics.py` is in the repository. The project lead has a local one, which nobody opens or changes | `git ls-files` |
| `psutil` is already a dependency | `pyproject.toml` |
| `ECProducer.update()` accepts a name of two parts at most | `main/share.py` |

## 2. Tasks

Paths are relative to `src/aiko_services/`. Unit tests are in `tests/unit/`.

| Task | Files | Tests, and what each asserts |
|---|---|---|
| T8.1 Specify | `documentation/design/recorder/record_form.md`, section 6.1 | None. A table with the name, type, unit and OpenTelemetry name of each metric. The project lead approves it before T8.2 |
| T8.2 Module | `main/utilities/metrics.py`, new. `concepts/utilities/metrics.md`, replaced | `test_metrics.py`, new, with no MQTT server. `test_a_counter_only_increases`, `test_a_histogram`, `test_the_process_sample`, `test_a_value_that_is_not_available_is_absent`, `test_no_recorder_code`: the module imports nothing from `recorder.py` |
| T8.3 Recorder | `main/recorder.py` | `test_recorder_metrics.py`, new. `test_one_publication_each_period`: 1,000 records give no publication of a count between two periods. `test_a_change_of_metrics_period`. `test_a_counter_a_client_changed_is_corrected`. `test_each_loss_is_counted`, one case for each counter. `test_metrics_are_not_recorded` |
| T8.4 Load test | `tests/performance/recorder_load.py`, new | A table: the rate where records are lost, and the limit that occurs first |
| T8.5 Cost | The same file | The metrics cost less than 2% of the maximum rate |
| T8.6 Defaults | None. A list for the project lead | |
| T8.7 Document | `concepts/recorder.md` | None. "How to find a bottleneck": what a person sees for each limit |

## 3. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit/test_metrics.py src/aiko_services/tests/unit/test_recorder_metrics.py src/aiko_services/tests/unit/test_recorder.py -q
```

Expected: all pass. The existing tests that read `metrics.records` after each
record change, because the publication is now on a timer. Show each of these
changes in the report.

## 4. Traps

- Before the merge, the project lead moves the local `metrics.py`. If not,
  `git` refuses to update that checkout. Say this in the pull request.
- Do not read a counter from the shared state. A client can write there.
- `metrics.process.cpu_percent` has three parts, and `ECProducer` refuses it.
  The names are `process.cpu_percent` and similar.
- The first `cpu_percent` of `psutil` is always 0.0. Do not publish it.
- `psutil` cannot give the number of open files on each system. Then the value
  is absent.

## 5. Not in this Epic

- A framework for metrics, and metrics of any other Service (D16)
- Stored metrics, and the OpenTelemetry SDK
