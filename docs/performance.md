# Synthetic class benchmark

Use this before a supervised trial to see how long learners wait to load work and request review. Run from the repository root in a clean local environment with Python 3.11 or later. No College credentials, student data, external Graph calls or running web server are needed.

```sh
python -m pip install -r mvp/requirements.txt
python -m pytest -q deployment/test_benchmark.py
python -m deployment.benchmark
```

By default the benchmark runs two separate cohorts of **15, 30 and 60 learners each**. These are illustrative sizes. The largest tests the current 60-row publication limit. Reuse the same machine and settings when comparing revisions. For example, compare a quiet class with a burst of simultaneous requests.

```sh
python -m deployment.benchmark --sizes 30 --concurrency 1
python -m deployment.benchmark --sizes 30 --concurrency 8
```

## What runs

Each size gets a new database or schema. The script uses the FastAPI endpoints through an in-process HTTP client with synthetic identities. It creates the schema from the application models and inserts only fictional rosters before timing begins. Existing application database URLs are ignored. The benchmark refuses staging and production modes.

| Phase | Work and checks |
| --- | --- |
| Publish | One bulk request per tutor in sequence. Every learner must receive exactly one action. |
| Board and privacy | Each tutor sees just their class. Each learner sees just their own action. A tutor and learner from the other class must each receive HTTP 404 for a private thread. |
| Start and submit | Up to eight requests at a time by default. Each action moves through the expected states and versions. The report must show all actions awaiting review. |
| Review and read back | At most two concurrent tutor reviews. Each learner sees one final decision on their closed action. |
| Reconcile | The QA report must match the final database totals with four structured workflow events per action. |

The main [benchmark workflow](../.github/workflows/performance.yml) runs SQLite and PostgreSQL 16 on the same CI runner. It creates a disposable PostgreSQL service with a random loopback port and a separate randomly named schema per size. Each schema is removed on exit. For a local PostgreSQL repeat use the same disposable service settings as the workflow, then supply its numeric host port via `--postgres-port`. Never point this command at a shared database.

## Reading the results

The two workflow steps emit one JSON line per size. Each line gives counts and timings only. A full run per backend covers 210 actions, 840 audit events and 1,074 requests. Any unexpected status, failed publication row, privacy breach, incorrect workflow state or report discrepancy fails the run.

- `p50_ms` and `p95_ms` are the nearest-rank median and 95th percentile in milliseconds. Timing starts after a slot opens and ends when the HTTP response arrives.
- `requests_per_second` is the phase request count divided by wall time, including waiting for a slot. A bulk request creates a whole class of actions. It counts as one request.
- `errors` counts unexpected HTTP responses. The two expected denials are successful privacy checks. The phases with only one or two observations are individual timings, too small to interpret as tail latency.

For a release review, compare several runs on equivalent hardware. Check correctness first, then compare the slower learner-board and submission requests alongside throughput. Agree an acceptable wait with tutors and learners before choosing a threshold. The benchmark excludes browser rendering, network delay, sign-in, scanning attachments and external services. It cannot establish production capacity.

## First local rehearsal

A single synthetic SQLite run on 24 December 2026 used Python 3.13 on Windows with the default concurrency cap of eight. All 1,074 requests met their expected status, and the final counts matched. The local environment lacked `python-docx`, so an import-only substitute was used for that run. Document creation was outside this workload. Use the fully installed CI jobs for comparisons.

| Learners per cohort | Requests | Learner board p95 (ms) | Submit p95 (ms) | Tutor review p95 (ms) | Submissions/s |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 15 | 158 | 55.53 | 532.49 | 105.41 | 48.86 |
| 30 | 308 | 38.82 | 596.17 | 106.92 | 58.60 |
| 60 | 608 | 38.13 | 436.70 | 88.59 | 54.43 |

Submission times varied more than board reads in this run. Recheck simultaneous writes on PostgreSQL before drawing conclusions about class size.
