# Pulse

Pulse is an experimental distributed gRPC load testing engine built with Rust,
Tokio, Kafka and Redis. It turns YAML scenarios into scheduled jobs, runs unary
RPCs using protobuf descriptors and combines the measurements into run summaries.

[Watch the 54-second demo](docs/media/pulse-demo.mp4) · [Run locally](#five-minute-local-demo) · [Latency and memory](docs/benchmarks.md#local-observations) · [Failure semantics](#failure-semantics) · [Known limitations](#verified-limitations)

## Architecture

![One scheduler sends jobs through Kafka to workers. Workers call the gRPC target and publish results. Aggregators merge them in Redis and publish summaries to Kafka.](docs/media/architecture.png)

[Full-size diagram](docs/media/architecture.png) · [Mermaid source](docs/media/architecture.mmd) · [Job lifecycle](#job-lifecycle) · [Architecture decisions](docs/adr/README.md)

Redis elects one scheduler to publish jobs to Kafka. Workers claim a lease
in Redis, call the gRPC target and send results to Kafka. Aggregators merge
the results in Redis and publish a summary for each run. Each Pulse replica
can perform all three roles.

When the target returns `UNAVAILABLE`, the worker records a failed measurement
and sends it along the usual results path. The dotted arrows show how Pulse
handles engine retries and dead letters.

## Delivery guarantee

> At-least-once target execution with deterministic job identities, lease-based
> duplicate suppression, durable terminal-event publication, and duplicate-tolerant
> result aggregation.

A crash between a target call and durable settlement can repeat the call.
Use target-side idempotency keys for side effects, or run only scenarios that
are safe to replay. Summary consumers should deduplicate by `(event_id, revision)`.

## Five-minute local demo

[Watch the captioned recording](docs/media/pulse-demo.mp4) (MP4, 1.3 MB).
In this run, two replicas handled 24 successful calls and four intentional
`UNAVAILABLE` responses. All three jobs settled without a retry or a dead letter.
Replaying one result raised the duplicate counter and left both summaries
unchanged. The clip shows excerpts from `make demo` at `8344473` with waits cut.

**Before running**, install Make, Bash, Docker with Compose v2, Python 3 and
`curl`. Rust and `protoc` run inside the image build. The demo uses its own
[local target](demo/grpc-target/src/main.rs) and publishes all six host ports on
`127.0.0.1`. Use a trusted host because the demo services use plaintext.
Each run **clears the volumes of the fixed `pulse-demo` Compose project** and
replaces the previous demo logs.

```bash
make demo
```

Look for `PASS` after the duplicate replay check. The first build may take a few
minutes. The stack stays up for inspection. Run `make demo-down` when finished.

<details>
<summary>Recorded output and local endpoints</summary>

The terminal draws the topology and replays a timestamped log of dispatch,
gRPC calls, results and source commits. Here are the key lines from the recording.

```text
JOBS       Kafka records=3, logical jobs=3, identical copies=0
RESULTS    Kafka records=3, logical results=3, identical copies=0
SUMMARIES  Kafka records=4, logical summaries=2, identical copies=2
RECOVERY   aggregate duplicate counter 0 -> 1 [ok]
RESULTS    Kafka records=4, logical results=3, identical copies=1
SETTLE     logical jobs=3, physical deliveries=3, source commits=3, uncommitted=0
POLICY     target failures caused automatic retries=0 and DLQ records=0
PASS       real target traffic, durable settlement and failure semantics verified
```

Physical record counts and worker placement can vary. The [verifier](demo/verify.sh)
checks logical identities, summary revisions, consumer offsets and per-node
metrics. The following addresses are available while the demo runs.

- Pulse A readiness/metrics: <http://127.0.0.1:29090/health/ready>,
  <http://127.0.0.1:29090/metrics>
- Pulse B readiness/metrics: <http://127.0.0.1:29093/health/ready>,
  <http://127.0.0.1:29093/metrics>
- Prometheus: <http://127.0.0.1:29091>
- gRPC fixture: `127.0.0.1:25051` (`pulse.demo.v1.DemoService/Echo`)
- Kafka: `127.0.0.1:29092`
- Redis: `127.0.0.1:26379`

Inspect `artifacts/demo/` for build output, runtime logs, the event ledger,
physical and logical Kafka records, readiness and metrics snapshots, consumer
offsets and the before/after replay evidence. Worker placement comes from logs
and is absent from the version 2 Kafka result contract.

</details>

<details>
<summary>Development prerequisites and network selection</summary>

Run `make doctor` to check the demo prerequisites plus Rust 1.88.0, rust-analyzer
and local `protoc`. Before creating either Compose network, Pulse chooses an
unused RFC1918 `/24`, checking Docker networks and available host routes.
It reuses the assigned subnet while the project is running. This also works
when Docker's default address pool is exhausted. Set `PULSE_DOCKER_SUBNET`
to override the selection.

</details>

## Why the failure model matters

- Redis coordination APIs return typed acquired/busy/completed/follower/error outcomes,
  dependency failure is never interpreted as duplicate, not-due, or success.
- Execution claims, renewals, completion, and release are atomic owner-checked Lua
  operations with lease-expiry recovery. Local validity is anchored before each Redis
  request, so slow responses consume rather than extend the lease budget.
- Scheduler windows and slices have deterministic identities, a Redis dispatch ledger
  advances only after every Kafka publication is acknowledged.
- Leadership has an opaque owner token and monotonic fence, stale leaders cannot mutate
  dispatch state after failover.
- Source offsets use broker-acknowledged synchronous commits only after a durable
  terminal disposition.
- Target gRPC status, transport failure, and deadline are measurements, not automatic
  whole-slice retries.
- Classified Pulse infrastructure failures publish attempt N+1 to the Kafka jobs topic
  with a deterministic identity and persisted `not_before_unix_ms`, attempt N is
  committable only after that retry and its Redis terminal state are acknowledged.
- Kafka polling is separated from settlement backoff by a bounded handoff queue, task
  sets are continuously reaped and shutdown drain is finite.
- Result aggregation and outbox maintenance have the same fail-stop Kafka polling
  envelope, leaving an uncertain result offset unsettled for duplicate-safe recovery.
- Fractional rates, including `0.1` scenarios/second, use monotonic time. Cross-slice
  concurrency uses quotient/remainder and never exceeds the configured global value.
- Per-slice results carry mergeable latency buckets. Duplicate/out-of-order aggregation
  durably merges them in Redis, ignores repeated deterministic execution identities,
  and publishes revisioned run summaries through a recoverable Redis outbox instead of
  averaging quantiles.

The normative invariants and crash-boundary diagram are in
[`ADR-0007`](docs/adr/ADR-0007-failure-model-and-delivery-semantics.md).

## Job lifecycle

```text
fenced scheduler
  -> prepare/resume deterministic Redis dispatch window
  -> publish only unacknowledged Kafka slices
  -> acknowledge each slice in the owner-checked ledger

Kafka source record
  -> validate contract (poison/permanent failure -> acknowledged DLQ)
  -> acquire renewable Redis execution lease
  -> run bounded scenario traffic
  -> publish deterministic result
  -> record owner-checked terminal outcome
  -> synchronously commit source offset

Kafka result record
  -> validate contract (poison/permanent failure -> acknowledged DLQ)
  -> atomically deduplicate and merge counts/histogram buckets in Redis
  -> synchronously commit result offset after durable acceptance
  -> publish complete/timed-out/late-complete summary revision from Redis outbox
  -> acknowledge exactly that outbox revision
```

Kafka publication and Redis acknowledgement are not one transaction. If Kafka accepts
an output and the process dies before Redis completion or source commit, redelivery can
republish the same deterministic output. That ambiguity prefers duplicates over loss,
the aggregator is duplicate tolerant.

## Failure semantics

| Failure point                                  | Recovery behavior                                                  |                         Offset committed? |                Duplicate possible? |
| ---------------------------------------------- | ------------------------------------------------------------------ | ----------------------------------------: | ---------------------------------: |
| Redis unavailable during claim                 | fail-stop, Kafka recovers unsettled source                         |                                        No |                 no target call yet |
| Execution lease already held                   | retain record in place, recheck terminal/expiry within poll budget | only after terminal verification/recovery |             no while lease is live |
| Crash after lease acquisition                  | lease expires, redelivery recovers                                 |                                        No |                                Yes |
| Stale worker resumes                           | owner check rejects renew/complete/release                         |                                        No |        recovery worker may execute |
| Target returns non-OK                          | publish failed measurement, do not replay slice                    |                      After durable result |                 no automatic retry |
| Request deadline                               | publish timeout measurement                                        |                      After durable result |                 no automatic retry |
| Result publication fails                       | bounded retry, then retain unsettled source                        |                                        No |              Yes on later recovery |
| DLQ publication fails                          | retain poison/permanent source                                     |                                        No |                 DLQ may be retried |
| Output acked, Redis completion fails           | redelivery may republish same event ID                             |                                        No |        Yes, ignored by aggregation |
| Redis completion succeeds, source commit fails | verify durable terminal state on redelivery                        |                        no proof of commit |             no target re-execution |
| Partial scheduler publication                  | resume only ledger-missing deterministic slices                    |                                       n/a |         ambiguous slice may repeat |
| Leadership lost during dispatch                | local stop plus Redis fence rejection                              |                                       n/a | next leader resumes missing slices |
| Shutdown during execution                      | stop intake, drain to deadline, leave ambiguity unsettled          |                        terminal work only |                                Yes |

## Implemented runtime

- Rust 2024/Tokio runtime with bounded launch and consumer queues.
- Scenario chains with shared context, generated/template values, and response
  extraction.
- Dynamic unary gRPC from protobuf descriptor sets, service/method startup validation,
  connect timeout, per-step deadline, and whole-scenario deadline.
- Fractional token-bucket pacing with explicit optional startup burst.
- Deterministic Kafka contracts (current version 2) for jobs, results, summaries,
  failures, and poison payloads.
- Configurable Kafka poll/session/prefetch, producer acknowledgements/idempotence,
  timeouts, partition/replication settings, and opt-in topic management.
- Redis `TIME`-based leader leases, monotonic fencing, recoverable dispatch ledgers,
  renewable execution leases, retained terminal outcomes, and durable run aggregation.
- A dedicated result consumer merges deterministic slices, persists deadlines and a
  bounded summary outbox, and publishes revisioned `ScenarioRunSummaryEvent` records.
- Explicit `ResultPublished`, `RetryPublished`, `DeadLetterPublished`,
  `DuplicateCompleted`, plus non-terminal `ExecutionLeaseBusy` and `RetryLater`
  dispositions. Busy rebalance redeliveries stay at the processor head until Redis
  exposes completion or lease recovery, dependency ambiguity still fails closed.
- Separate `/health/live`, `/health/ready`, and `/metrics` routes.
- Prometheus metrics, Grafana assets, Kubernetes application/demo separation, CI,
  supply-chain checks, ADRs, runbooks, and evidence policy.

## Dry-run and scenario shape

Validate the repository scenario and print the exact slice rate/concurrency plan without
starting Kafka/Redis or generating target traffic:

```bash
make validate-config
```

The same mode is available directly with `PULSE_DRY_RUN=true`. Non-local targets must
be exactly allowlisted with `PULSE_TARGET_ALLOWLIST`, the broad
`PULSE_ACKNOWLEDGE_NON_LOCAL_TARGETS=true` escape hatch must be a conscious operator
choice.

A scenario-start rate is not raw request rate: each scenario can contain several unary
steps.

```yaml
version: 1
scenarios:
  - name: LocalUnaryDemo
    endpoint: http://grpc-target:50051
    scenarios_per_sec: 0.5
    max_concurrency: 2
    duration: 10s
    repeat:
      type: once
    partition_key_strategy: execution_key
    steps:
      - protocol: grpc
        service: pulse.demo.v1.DemoService
        method: Echo
        request_fields:
          message: "${gen.uuid}"
        extract:
          echoed_message: message
```

Supported expressions include `${ctx.key}`, `${gen.uuid}`, `${gen.phone}`, and
`${gen.int:1:100}`. See [`demo/scenarios.yaml`](demo/scenarios.yaml) for the executable
fixture and [`docs/configuration.md`](docs/configuration.md) for all environment
variables and validation relationships.

## Health, shutdown, and operations

Readiness requires parsed configuration, reachable Redis, usable partitions on
all four [Kafka topics](docs/configuration.md#kafka), initialized producers and
consumers, loaded scenarios and an accepting worker. It becomes false when shutdown
drain begins. Liveness checks whether the process can answer, so dependency outages
alone do not trigger a restart loop.

Shutdown becomes unready, stops leadership/scheduling/intake, keeps bounded work alive
for terminal settlement, drains to the configured deadline, relinquishes owned leases
where safe, and leaves ambiguous records uncommitted for redelivery. Kubernetes
termination grace exceeds that application deadline.

Operational procedures:

- [`docs/operational-safety.md`](docs/operational-safety.md)
- [`docs/runbook.md`](docs/runbook.md)
- [`docs/dlq-operations.md`](docs/dlq-operations.md)
- [`docs/slo-alerts.md`](docs/slo-alerts.md)

## Kubernetes deployment boundary

- `k8s/base`: Pulse application resources only.
- `k8s/demo`: deterministic gRPC fixture plus explicit single-node
  Kafka/Redis/Prometheus/Grafana resources.
- `k8s/overlays/kind`: self-contained local exercise, includes application, target,
  and demo dependencies with recurring healthy and expected-failure traffic.
- `k8s/overlays/staging` and `prod`: app-only examples requiring externally managed
  dependencies and monitoring.

```bash
make k8s-validate
```

Production-oriented overlays disable topic management, require a Redis secret file,
and use an explicit image version placeholder. Replace it with a reviewed digest. The
single-node demo resources are not a production Kafka/Redis architecture. See
[`k8s/README.md`](k8s/README.md).

## Verification

```bash
make ci
make test-integration-compose   # requires a working Docker daemon
make supply-chain-check         # builds/scans both images and writes SBOM/scan artifacts
make release-validate
```

`make ci` runs formatting, Clippy with warnings denied, all Rust targets/features,
deterministic Tokio and contract tests, the runtime smoke benchmark, Compose syntax,
descriptor generation, release consistency, and every Kubernetes render. Compose-backed
Kafka/Redis tests remain separate because they start services.

Across [three local runs](docs/benchmarks.md#local-observations), healthy calls
averaged 21.68–21.71 ms including the fixture's 20 ms delay. The two Pulse
processes used at most 36.29 MiB of combined RSS in the samples. Each run
lasted three minutes after warmup. [Recompute the results offline](docs/evidence/README.md#verify-offline).

CI runs a separate no-op scheduling benchmark to catch severe regressions.
New results should follow the [evidence policy](docs/evidence-policy.md).

## Verified limitations

- Target calls can repeat after a crash. See the [failure model](docs/adr/ADR-0007-failure-model-and-delivery-semantics.md)
  for the ordering of Kafka publication, Redis completion and offset commits.
- Every leased terminal send attempt is Redis owner-checked immediately before Kafka
  publication, but that check and broker acknowledgement are not atomic. A process
  pause in the remaining interval can publish a deterministic stale output, Redis
  prevents its source commit, aggregation deduplicates results, and an orphan retry can
  add target traffic. Eliminating this requires a fenced execution outbox.
- A crash after Kafka acknowledges a summary but before Redis acknowledges its
  outbox revision may republish that revision. Consumers must deduplicate by
  [event ID and revision](docs/compatibility.md#current-support-window).
- There is no separate delayed-retry topic or broker-side delay. Retry intent and its
  `not_before_unix_ms` are durable in the normal Kafka jobs topic, while bounded local
  deferral can head-of-line block one processor (the independent bounded consumer pump
  continues polling until its handoff queue is full).
- Dynamic gRPC supports plaintext unary HTTP/2 targets (`http://`) only. This build
  rejects `https://` at startup because tonic TLS transport is not enabled. HTTP,
  WebSocket, and gRPC streaming are intentionally out of scope while failure semantics
  are being hardened.
- Kafka SASL/TLS configuration and full Redis TLS certificate/auth support are not yet
  exposed. Redis uses a single configured endpoint rather than native Cluster/Sentinel
  discovery, though multi-key Lua keys are hash-tag compatible. Dynamic gRPC has no
  TLS, custom-CA, or mTLS configuration path, use it only on a trusted network.
- Retry age is exported without identity labels as
  `pulse_worker_retry_job_age_seconds`, aggregate state remains bounded outcome counters
  rather than a per-run gauge. Use Kafka lag and the durable Redis outbox for a specific
  run, never add unbounded `run_id` labels.
- Kafka assignment epochs fence buffered commits across a real Compose-broker
  rebalance, and the test proves a fresh group member receives and commits the
  redelivery. Full-runtime long-scenario rebalances, managed Kafka variants, and
  prolonged rebalance/chaos runs remain environment-specific evidence requirements.
- Readiness can stay green when a changed plan conflicts with a retained dispatch
  window. Pulse rejects the change. Follow the [plan recovery procedure](docs/runbook.md#active-dispatch-window-rejects-a-changed-plan)
  to restore the prior plan and finish that window.
- The kind/Compose brokers and Redis are deterministic demo fixtures, not HA or durable
  production dependencies.

## Documentation map

`make docs-validate` checks local Markdown links, images, heading anchors
and evidence archive checksums. Stage new destinations so the check can see them.
Test the five local HTTP links while the [demo](#five-minute-local-demo) is running.

- [Architecture decisions](docs/adr/README.md) explain delivery, leases,
  fencing, dispatch recovery, retries, aggregation, rate distribution and shutdown.
- [Reliability testing](docs/reliability-testing.md) lists fault scenarios
  and the criteria for evaluating chaos tests.
- The [compatibility policy](docs/compatibility.md) covers scenarios, Kafka
  records, configuration and metrics.
- The [rollout plan](docs/rollout-plan.md) lists checks for each deployment stage.
- [Benchmarks](docs/benchmarks.md) and [raw evidence](docs/evidence/README.md)
  cover latency, memory and how to repeat the measurements.
- The [evidence policy](docs/evidence-policy.md) defines what to capture and
  which claims the data supports.

## Release consistency

The crate/lockfile and deployment examples identify the next release as `0.2.0`,
existing tags `v0.1.0` through `v0.1.2` are recorded in the changelog. Rust 1.88.0 is
pinned for local tooling, rust-analyzer, CI, and Docker.
Before a future tag, update the crate, lockfile, and changelog together:

```bash
make release-validate VERSION=0.2.0
make release-tag VERSION=0.2.0
```

## License

[MIT](LICENSE)
