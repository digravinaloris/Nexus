# Rust evaluation roadmap

**Status:** Planned — evaluation only; Flask remains the primary web backend.

## Objective
Evaluate whether a small, isolated Rust service can improve a measurable Nexus workload without rewriting the website.

## Architecture direction
- Keep Flask as the primary backend for the dashboard, OAuth/session handling, administration, and bot integration.
- Keep the existing HTML/CSS/JavaScript frontend; no frontend rewrite is planned.
- Consider Rust with Axum for one bounded internal API or CPU-/I/O-intensive service only after an architecture review.
- Preserve the JSON health response at `/` and all existing Flask route contracts.

## Work items
1. Inventory backend workloads and identify a low-risk candidate where profiling shows a real bottleneck.
2. Define a language-neutral API contract, authentication/authorization boundary, timeouts, error mapping, observability, and failure behavior.
3. Build an isolated Axum proof of concept on a dedicated branch; it must be disabled by default and not receive production traffic.
4. Add unit, integration, contract-compatibility, and security tests.
5. Benchmark Flask and Rust under identical hardware, inputs, concurrency, and test duration. Record latency percentiles, throughput, CPU, memory, startup time, and operational overhead.
6. Document dependency, build, deployment, monitoring, and maintenance costs.
7. Make an explicit go/no-go decision. Retain Flask if the measured benefit does not justify the added complexity.

## Guardrails
- No full rewrite and no migration of OAuth, sessions, moderation, or other security-sensitive flows in the first experiment.
- No production deployment, DNS changes, secret changes, Cloudflare provisioning, or traffic cutover as part of the evaluation.
- The prototype must be reversible and isolated from the existing Flask process.
- Any future production migration requires a separate reviewed PR and explicit operational approval.

## Exit criteria
The evaluation is complete only when the prototype's tests pass, benchmark results are reproducible, security and failure modes are reviewed, and a written decision explains whether Rust provides enough benefit to justify maintaining a second backend runtime.
