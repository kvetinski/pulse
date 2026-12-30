# Latency and memory evidence

The [results and measurement method](../benchmarks.md#local-observations) cover
three independent runs at `8344473`. Each ZIP contains one `pulse-8344473/`
directory. Extract each archive separately. All three used the same release
image IDs, descriptor, workload and collector.

| Run | Measurement interval on 2026-12-30 (UTC) | Archive |
| --- | --- | --- |
| 1 | 07:31:05.128–07:34:05.130 | [Run 1](evidence-8344473.zip) |
| 2 | 08:00:00.058–08:03:00.059 | [Run 2](evidence-8344473-2.zip) |
| 3 | 08:04:13.722–08:07:13.724 | [Run 3](evidence-8344473-3.zip) |

## Verify offline

From the repository root, run the following in Bash with Python 3.7 or later,
`unzip`, `diff` and GNU `sha256sum`. This checks the [archive hashes](SHA256SUMS),
then verifies each manifest and file list. The two analysis scripts inside
each archive read local files. They require no Docker daemon.

```bash
(
  set -euo pipefail
  cd docs/evidence
  sha256sum -c SHA256SUMS
  for archive in evidence-8344473*.zip; do
    work=$(mktemp -d)
    unzip -q "$archive" -d "$work"
    (
      cd "$work/pulse-8344473"
      sha256sum -c bundle-manifest.sha256
      sha256sum -c files.sha256
      python3 summarize.py | diff - summary.json
      python3 crosscheck.py | diff - crosscheck.json
    )
  done
)
```

A successful comparison prints no diff. Inspect the raw records to audit a figure.

- `pulse-{a,b}-{0,60,120,180}.prom` holds each replica's Prometheus responses
  at the measurement boundaries. `rss.csv` holds the paired RSS samples in KiB.
- `summary.json` gives the one-minute splits and combined results. Each
  deployment contributes one observation to the published comparison.
- `crosscheck.json` compares the count in each interval with `grpc-target.log`
  and accounts for the job, result, summary and DLQ topic exports. The topic
  reads span startup through separate snapshots taken after measurement.
  Run 1 reconciles every exported record. Runs 2 and 3 also list windows
  scheduled after the last sample in `post_window_exports`.
- `environment.json`, `images.json`, `effective.yaml`, `window.json`,
  `commands.jsonl` and `limitations.txt` describe the setup and its limits.
  Local image IDs identify the built images. Rebuilding from the same commit
  may yield different IDs.

## Repeat the workload

Use a Linux Docker host with the [demo prerequisites](../../README.md#five-minute-local-demo),
Git, the pinned Rust toolchain and the six demo ports available. Stop any
running demo first. The build updates the two local demo image tags. Use
the default demo ports and keep the `pulse-observe-bnifn70i` project name
free. From the repository root, extract the collector and use a
fresh checkout of the measured revision. The collector adjusts that revision's
Compose file to bind published ports to loopback and use the recurring fixture.

```bash
work=$(mktemp -d)
unzip -q docs/evidence/evidence-8344473-3.zip -d "$work"
capture="$work/pulse-8344473"
git clone --quiet --no-hardlinks . "$work/src"
(
  set -eu
  cd "$work/src"
  git checkout --quiet --detach 8344473
  docker build -f demo/Dockerfile.pulse -t pulse-demo-runtime:local .
  docker build -f demo/grpc-target/Dockerfile -t pulse-demo_grpc-target:latest .
  for n in 1 2 3; do
    run="$work/run-$n"
    python3 "$capture/observe.py" "$run"
    python3 "$capture/summarize.py" "$run" > "$run/summary.json"
    (cd "$run" && python3 "$capture/crosscheck.py" > crosscheck.json)
  done
)
```

The collector uses an isolated Compose project and removes its containers and
volumes after each run. Keep the resulting directories separate from the published
bundles. Inspect mismatches before drawing conclusions. For any new publication,
follow the [evidence policy](../evidence-policy.md), including redaction, file
hashes and a fresh manifest.
