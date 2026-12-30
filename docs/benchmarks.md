# Benchmarks

## Local observations

On 2026-12-30 we ran the [recurring unary scenarios](../k8s/overlays/kind/scenarios.kind.yaml)
on three fresh Docker Compose stacks at `8344473`. Each had two Pulse replicas
and one [Echo target](../demo/grpc-target/src/main.rs) with a **20 ms delay**
per call. These observations describe a low fixed load on one shared host.
They cannot establish maximum throughput or production memory requirements.

| Run and raw data | Healthy calls | Healthy errors | Calls/s | Mean latency | Median RSS | Max sampled RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [1](evidence/evidence-8344473.zip) | 1,068 | 0 | 5.93 | 21.70 ms | 35.75 MiB | 36.29 MiB |
| [2](evidence/evidence-8344473-2.zip) | 1,087 | 0 | 6.04 | 21.71 ms | 35.91 MiB | 36.18 MiB |
| [3](evidence/evidence-8344473-3.zip) | 1,098 | 0 | 6.10 | 21.68 ms | 35.29 MiB | 35.73 MiB |

Each row covers 180 seconds after a 30-second warmup. RSS is the paired sum
for **both Pulse processes**. Each run also recorded 12 deliberate
`UNAVAILABLE` responses in a separate scenario, excluded from healthy latency.
[Verify the archives or repeat the workload](evidence/README.md).

### Reading the results

- **Load.** `KindUnaryHealthySoak` schedules 12 scenario starts/s across two
  slices for five seconds every ten seconds, with a concurrency limit of four.
  Each scenario has one RPC. The observed rate includes idle intervals and
  depends on where slices fall relative to the sample boundaries.
- **Latency.** [The timer](../src/application/runner.rs) includes the target
  response and excludes Kafka queueing, dispatch and offset settlement. Divide
  the sum of healthy duration deltas by the sum of healthy count deltas across
  both replicas. Across runs the means ranged from 21.68 to 21.71 ms. In each run,
  **p50, p95 and p99 all fell in the same interval, above 10 ms and at most
  25 ms**. Every successful observation fell in that [histogram bucket](../src/infrastructure/metrics/mod.rs).
  The data cannot resolve finer differences between those percentiles.
- **Memory.** We read each Pulse process's resident set size from `/proc/1/status`
  every two seconds, then added the two readings at each of 90 sample times.
  This excludes the broker, Redis, target and Prometheus. RSS can double-count
  shared pages and polling can miss brief peaks. The maximum sampled
  sum ranged from 35.73 to 36.29 MiB across runs. Three minutes per run cannot
  establish long-term memory stability.
- **Environment.** Rust 1.88.0 release builds on Linux 6.8.0-155-generic,
  Ryzen 7 5800H, 16 logical CPUs, 15.0 GiB RAM, Docker 20.10.14 and Compose
  2.3.3. All runs used the same local image IDs and inputs. No containers
  restarted during measurement. One earlier interrupted capture was discarded.
- **Completeness.** Target logs agree with the measured counts in each
  one-minute interval. From startup through measurement end, each stack
  exported 30 distinct scheduled windows with all slices accounted for.
  All three DLQ exports were empty. We read the Kafka topics one at a time
  while new work continued. Later windows appear in some exports, so the
  full file lengths can differ. For example, run 3 exported 54 jobs and 56
  results. The two additional results belong to a window scheduled after
  the final sample.

### Evidence and scope

The [evidence policy](evidence-policy.md) reserves controlled benchmark claims
for a dedicated environment. Each archive includes the raw Prometheus responses,
RSS samples, Kafka records, fixture logs, inputs, image IDs, scripts and checksums.
The [CI report generator](../scripts/reliability/generate_ci_perf_artifacts.sh)
uses synthetic inputs to test rendering. The no-op runner checks below exercise
internal scheduling. Only the local observations above measure the Echo workload.

## Historical observations from 2026-03-02

> **Historical, incomplete evidence.** These measurements predate the current failure
> model and evidence-bundle policy. Raw Prometheus responses, image digest, dirty state,
> scenario/descriptor hashes, full dependency and target configuration, result
> completeness, and failure timeline were not retained. They are useful context only
> and are not authoritative capacity claims. See the [evidence policy](evidence-policy.md).
> The old account-service scenario definition was not retained. The path named below
> now contains the repository-owned kind fixture and cannot reproduce these numbers.

### Environment

- Host OS: Linux 6.8.0-101-generic x86_64
- CPU: AMD Ryzen 7 5800H (16 vCPU reported by `nproc`)
- Rust toolchain: `cargo 1.92.0`, `rustc 1.92.0`
- Docker: `20.10.14`
- Kubernetes context: `kind-account`
- Kubernetes versions:
  - client: `v1.23.5`
  - server: `v1.29.2`
- Pulse deployment mode for gRPC scenarios: Kubernetes (`k8s/overlays/kind/scenarios.kind.yaml`)

### Method

- Source of truth for scenario throughput/latency/error:
  - Prometheus queries over a 1h window.
- Source of truth for Pulse resource usage:
  - `kubectl top pods -n pulse-dev -l app=pulse` snapshot.
- Source of truth for runtime micro-benchmark:
  - `cargo run --release --bin pulse_bench --offline`.

### Scenario results

Notes:
- `QPS` below is scenario executions/sec (not raw request/sec).
- Error rate is derived from `success` and `failure` scenario counters.
- Latencies are scenario end-to-end (seconds converted to ms).

| Scenario | Profile | QPS (observed) | p50 ms | p95 ms | p99 ms | Error rate | Pulse CPU/Memory |
|---|---|---:|---:|---:|---:|---:|---|
| DynamicGrpcGetStaticBase64 | `20 sps`, `20` concurrency, 3-step create/get/delete | 2.85 | 3.33 | 18.96 | 81.49 | 0.00% | 3-9m CPU, 4-12Mi mem (3-pod snapshot) |
| DynamicGrpcCreateGet | `3 sps`, `10` concurrency, once | 0.015 | 3.00 | 4.80 | 4.96 | 0.00% | 3-9m CPU, 4-12Mi mem (3-pod snapshot) |
| RunnerNoop (internal) | `pulse_bench` runner mode, 20 runs | 390.62 started/s | n/a | n/a | n/a | 0.00% | local process benchmark (not k8s load) |

Prometheus values used:
- `DynamicGrpcGetStaticBase64`
  - `qps_success_1h=2.8523870281803543`
  - `p50_s_1h=0.0033279845225901903`
  - `p95_s_1h=0.01895741324921136`
  - `p99_s_1h=0.08149494949494959`
  - `total_success_1h=10272.254628985509`
- `DynamicGrpcCreateGet`
  - `qps_success_1h=0.015051664285714281`
  - `p50_s_1h=0.003`
  - `p95_s_1h=0.0048000000000000004`
  - `p99_s_1h=0.00496`
  - `total_success_1h=54.203618571428564`

### Historical build profile comparison

The earlier no-op test measured 380.08 starts/s in the dev profile and
390.62 starts/s in release (+2.77%). Both runs used the command below,
omitting `--release` for the dev build. These two observations have no
repeat measurements to quantify variance.

## Regression Thresholds

### CI-Enforced Smoke Thresholds (`pulse_bench`)

These are noisy shared-runner smoke checks enforced in `make ci-check`. They may catch a
catastrophic regression but are not performance or capacity evidence.

| Metric | Threshold | Source |
|---|---:|---|
| Catastrophic-regression floor | `runner_noop started_per_sec >= 20` | `pulse_bench` output |
| Latency ceiling | `runner_noop avg_run_ms <= 200` | `runner_elapsed / runs` in `pulse_bench` |
| Error-rate ceiling | `runner_noop drop_ratio <= 0.0` | `1 - finished/started` in `pulse_bench` |

Runtime env vars for overrides:
- `PULSE_BENCH_MIN_STARTED_PER_SEC` (default `20`)
- `PULSE_BENCH_MAX_AVG_RUN_MS` (default `200`)
- `PULSE_BENCH_MAX_DROP_RATIO` (default `0`)

### Historical Runtime Smoke Guardrails

These environment-specific thresholds were used on demand by the former kind/account
stack. They are retained unchanged as historical context:

| Scenario | Throughput floor | p95 max | p99 max | Error rate max |
|---|---:|---:|---:|---:|
| kind: DynamicGrpcCreateGetDeleteCanary | `>= 0.01` scenario/s | `<= 50 ms` | `<= 200 ms` | `<= 0.5%` |
| staging template: StagingGrpcCreateGet | `>= 0.01` scenario/s | `<= 80 ms` | `<= 250 ms` | `<= 0.5%` |
| staging template: StagingGrpcCreateGetDelete | `>= 0.05` scenario/s | `<= 80 ms` | `<= 250 ms` | `<= 0.5%` |
| prod template: ProdGrpcCanaryCreateGetDelete | `>= 0.003` scenario/s | `<= 100 ms` | `<= 300 ms` | `<= 1.0%` |

The staging/prod rows are retained configuration templates only. The app-only overlays
do not deploy Prometheus, and these values have not been revalidated as SLOs.

### Current Kind Fixture Smoke Guardrail

The self-contained kind overlay now runs a different scenario and target. Its current
CSV is a coarse operational smoke gate, chosen to catch missing traffic or severe
regressions. The historical measurements above use a different target.

| Scenario | Throughput floor | p95 max | p99 max | Error rate max |
|---|---:|---:|---:|---:|
| kind: KindUnaryHealthySoak | `>= 1.0` scenario/s | `<= 250 ms` | `<= 500 ms` | `<= 1.0%` |

Record a fresh evidence bundle before tightening or citing this guardrail.

```bash
make k8s-deploy-kind
make k8s-soak-chaos K8S_OVERLAY=kind SOAK_DURATION_SEC=1800
make k8s-check-performance K8S_OVERLAY=kind PERF_WINDOW=30m
```

## Run the smoke checks

Run the no-op benchmark after caching the Rust dependencies.

```bash
PULSE_BENCH_TOKEN_BUCKET_ITERATIONS=1000 \
PULSE_BENCH_RUNNER_ITERATIONS=20 \
cargo run --release --bin pulse_bench --offline
```

Inspect the current kind fixture in an existing deployment.

```bash
kubectl --context kind-account -n pulse-dev top pods -l app=pulse
kubectl --context kind-account -n pulse-dev exec deploy/prometheus -- \
  sh -lc "wget -qO- 'http://127.0.0.1:9090/api/v1/query?query=sum%20by%20(scenario%2Cstatus)%20(rate(pulse_scenario_executions_total%5B1h%5D))'"
```
