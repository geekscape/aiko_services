# Recorder playbooks: steps for each Epic

**Status:** From Epic E0 (T0.5), 2026-12-29. Waits for the project lead's
review.

**Summary.** Each Epic, E1 to E10, has a playbook in this directory. A playbook
says what to change, which tests to write, and which commands prove the work.
This document has the steps that are the same for each one. The playbooks have
no design: the design is in the [plan](recorder_mvp_plan.md), and the contracts
are in [recorder.md](../../concepts/recorder.md),
[registrar.md](../../concepts/registrar.md) and
[record form](record_form.md).

| Playbook | Epic | Read also |
|---|---|---|
| [E1](playbook_e01.md) | UTC log records at the source | Plan 4.6 |
| [E2](playbook_e02.md) | A safe store for records | Plan 4.2, 4.8, 4.15. Record form |
| [E3](playbook_e03.md) | Recorder persists and restores log records | Plan 4.1, 4.2, 4.9, 4.13, 4.15, 4.16. `recorder.md`, "Specification" |
| [E4](playbook_e04.md) | Each Service follows the current primary | Plan 4.3. `registrar.md`, "Specification" |
| [E5](playbook_e05.md) | Registrar history | Plan 4.1, 4.3, 4.9, 4.13. Both specifications |
| [E6](playbook_e06.md) | Change stored records | Plan 4.12, 4.15, 4.16. Record form, section 5 |
| [E7](playbook_e07.md) | Dashboard log view | Plan 4.4 |
| [E8](playbook_e08.md) | Recorder metrics | Plan 4.10, 4.13 |
| [E9](playbook_e09.md) | Recorder Dashboard page | Plan 4.10, 4.13, 4.14 |
| [E10](playbook_e10.md) | Proof, operation and documentation | Plan 1, 4.11 |

## 1. Before the first task

1. The project lead approved this playbook, and the Epics that it needs are
   merged.
2. Read section 11.1, "Rules", of the plan, and the sharp edges in `g_03`.
3. Make sure of each statement in the part "Statements to make sure of first".
   Line numbers are for commit `b4fe2f3`. Search for the name, and not for the
   number. If a statement is not true, stop and ask.
4. Run the unit tests, and keep the list of failures. At `b4fe2f3` the result
   was 1,833 passed, 11 skipped and 6 expected failures.

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit -q
```

Use a Python environment that has the dependencies of `pyproject.toml`. Do not
install a package without the project lead's approval.

## 2. For each task

1. Write the test, and see it fail for the correct reason.
2. Write the code. Change only the files that the task lists.
3. Run the tests of the task, then all unit tests.
4. For a damage test, take the rule out and see the test fail. Count the
   damage that the test made.
5. Commit with a list of file names. Do not push.
6. In E2 to E6, stop after the task and report.

## 3. Integration tests

They use a private MQTT server. T1.6 makes the helper for this. No test uses
port 1883 or the namespace `aiko`. A test stops only the processes that it
started, each by its process id.

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/integration/TEST_FILE -q
```

A test that is skipped is not a test that passed. Report the skipped tests.

## 4. At the end of the Epic

1. All unit tests pass, except the failures from before the work.
2. The lint and the document checks pass:

```bash
flake8 . --select=E9,F63,F7,F82 --extend-exclude '.venv,.hatch,venv*'
```

```bash
python3 documentation/tools/asd_ste100_lint.py FILE
```

```bash
python3 documentation/tools/check_self_containment.py --future-stems documentation/tools/constitution_stems.txt FILE
```

3. Update the documents that the Epic changed. In a "Specification" section,
   move what now operates to the usual sections.
4. Get the review that section 11.2 of the plan names. Correct what it finds.
5. Write the conclusion, as in section 5, "How each Epic ends", of the plan.
   Put it in the description of the pull request. Constitution changes are
   proposals, in a separate pull request.
6. Stop. The next Epic waits for approval.
