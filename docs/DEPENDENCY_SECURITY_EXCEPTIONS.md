# Dependency security exceptions

## Pillow — CVE-2026-137940

- **Affected package version currently available from the configured PyPI index:** Pillow 13.0.0.
- **Advisory status:** GitHub's reviewed advisory lists versions `<= 13.0.0` as affected and no patched PyPI release as of 2026-12-22.
- **Upstream fix status:** Pillow PR [#10641](https://github.com/python-pillow/Pillow/pull/10641) was merged as commit `f1d7ae1`, but the fix has not yet been published in a Pillow release.
- **Why CI temporarily ignores this advisory:** as of 2026-12-22, the configured package index exposes Pillow only through 13.0.0, so there is no fixed version to select yet; Pillow 13.0.0 remains the latest available release and is still flagged by the advisory.
- **Reachability assessment:** Nexus uses Pillow in `services/welcome.py` for image open/convert/resize, avatar masking, and PNG encoding. That code does not invoke `PIL.ImageMath` or its integer divide/modulo operators, which are the affected operations in this advisory. The advisory describes a crash only when those operators process the crafted image and the specific integer operands.
- **Regression guard:** `tests/test_dependency_security_exceptions.py` scans production Python sources and fails if `ImageMath`, `_imagingmath`, or `lambda_eval` usage is introduced, so this reachability assumption is continuously checked.
- **Temporary mitigation:** the exception is applied only to requirements manifests that directly declare Pillow (currently the root `requirements.txt`). Other manifests, the Cloudflare spike dependencies, and transitive-only findings are audited without this exception. All other reported vulnerabilities continue to fail the audit.
- **Removal condition:** remove the ignore and raise the minimum Pillow requirement to the first released version containing commit `f1d7ae1` as soon as it is available from the package index. Re-run the full dependency audit and application tests.

This is a narrow, documented reachability exception, not a claim that Pillow 13.0.0 is fixed. Reassess if Nexus adds `ImageMath` operations or processes untrusted image inputs through those operators.
