# LLDP-SyncD
SONiC Switch State Service sync daemon for LLDP data. 

See the [SONiC Website](https://sonic-net.github.io/SONiC/) for more information about the SONiC project.

## Bazel on AMD64

The Bazel path targets native Debian Trixie AMD64 with Python 3.13. It builds
the existing `sonic-d` 2.0.0 distribution and an installed runtime TAR for
`docker-lldp`. It does not produce Debian packages. The existing Make/setuptools
path remains available.

Local builds and CI use the maintained SONiC registry `main` and Bazel Central
Registry, as declared in each workspace's `.bazelrc`. The published
`tar.bzl@0.10.5.sonic.2` preserves timestamps, and
`rules_distroless@0.9.4.sonic.26` supplies the public C++ imports compatible with
Bazel 8.5.1. No temporary catalog or registry flags are needed.

```sh
bazel build //:sonic_dbsyncd_wheel //:sonic_dbsyncd_runtime
cd tests/bazel
bazel test //:unit_tests //:installed_wheel_test
```

The source libraries live beside their code in `src/sonic_syncd/BUILD.bazel`
and `src/lldp_syncd/BUILD.bazel`. Add new Python modules to those packages;
the maintained package globs include them. Update `setup.py` and the explicit
wheel definition together when adding another package, dependency or data file.
CI compares wheel payload and metadata with the original distribution and runs
the complete original suite with its existing mocks.

Consumers can depend on `@sonic_dbsyncd//:lldp_syncd` or install
`@sonic_dbsyncd//:sonic_dbsyncd_runtime` directly as an OCI layer. The wheel
contains only this repository's files. Common owns the reusable native binding;
the consuming application supplies that binding and `sonic-py-common`. The
module command remains `python3 -m lldp_syncd`.

The upstream wheel builder marks ZIP entries executable. The runtime TAR uses
upstream BSD tar and `rules_pkg` to preserve the legacy non-executable Python
files (0644), directories (0755), root ownership and zero timestamps. It retains
the installed wheel's bytes and metadata. Image consumers use the runtime TAR
to preserve that permission contract.

The test-only application under `tests/bazel` declares those external owners
and the existing config-engine requirements lock. The installed-wheel test
removes owner source paths, checks the TAR against the exact wheel, imports its
modules, checks entrypoint dispatch and writes to a private Redis process through
the real Common binding. Only the entrypoint dispatch check mocks the daemon
loop; Docker integration must additionally exercise the real `lldpd` commands
and long-running daemon. Declared external/native test dependencies are borrowed
from Bazel runfiles, so this check does not establish independent installation
of the entire dependency closure.

The standard `rules_python` wheel rule supports the distribution's runtime
metadata, author, classifiers, license and extras. It has no `Maintainer` or
`Maintainer-email` attributes. The unchanged `setup.py` retains those two legacy
contact fields; the wheel receipt records this metadata difference explicitly.

CI retains wheel/TAR hashes, resolved module graphs, generated module lockfiles,
source test inventory and installed-wheel receipts. Generated `MODULE.bazel.lock`
files are CI evidence, not manually maintained inputs.

## Bazel-only merge queue

`Merge readiness` preserves the existing required PR checks, including their
configured app bindings, but requires only `Bazel queue validation` on
`gh-readonly-queue/master/*` commits. The queue check succeeds only after every
job in the existing Bazel workflow succeeds; skipped, cancelled, missing, or
failed jobs do not pass. Bazel remains optional on ordinary PRs.

The trusted reporter runs from the default branch, never from PR or queue
code. It checks both PR-head and test-merge results, preferring matching
test-merge results per producer when present, and reconciles on
check/status and relevant workflow events. Head results from producers
absent on the test-merge commit remain required. Only the event's affected PRs or queue SHA are
reconciled; there are no scheduled or full-repository scans. Manual runs
require a `pull_request` number; rerun the relevant CI workflow to retry
queue reconciliation. A read-only job resolves the publication SHAs first. Report jobs serialize
fresh evaluation and publication by destination SHA across PR-head,
test-merge, and manual events, with independent jobs for unrelated SHAs. Existing PR pipelines,
tests, coverage reporting, Semgrep, and CodeQL remain unchanged. Queue refs
do not run those legacy pipelines or scans; no coverage-app changes are needed.

### Administrator activation after merging

**Activation blocked:** GitHub Actions does not uniquely identify this reporter.
Another workflow can emit a check named `Merge readiness`. Do not replace
existing required checks or activate aggregate enforcement until a separately
trusted reporter identity is configured. This decision is deferred; the steps
below describe the intended rollout, not permission to activate it now.

PRs associated with the same event combine test-merge results conservatively.
Actions checks are bound to their workflow, and independent producers
cannot mask failures. PR reconciliation failures revoke known PR-head statuses without invalidating
independently evaluated queue commits; queue errors are isolated per SHA.
Event PR metadata and an independent associated-PR lookup identify affected
heads without repository-wide discovery, including test-merge-to-head mapping.
Queue readiness requires the latest Bazel merge-group run/attempt to complete
successfully and all configured gates to pass; unfinished or missing gates
cannot reuse an earlier run's success. Run metadata is rechecked after reading
the latest jobs. Delayed events from older executions cannot override
verified completion of the current run. A queue SHA also identified as a PR head in the event payload is blocked
because one status cannot represent both policies independently.
Revocation remains best effort if all target discovery or status writes fail.

1. Run the `Merge readiness` workflow on `master` with a `pull_request`
   number and verify its status on that PR. The new trusted workflow cannot be exercised from this fork PR.
2. In **every** branch protection and ruleset applying to `master`, replace
   the individual required-status entries with only `Merge readiness`, using
   GitHub Actions as the expected source. Keeping the old individual entries
   would make the queue wait for checks that intentionally do not run there.
3. Preserve required reviews and other non-CI protections, then enable
   **Require merge queue**. Use a status-check timeout that accommodates the
   longest existing Bazel job plus runner waiting and reporter reconciliation.
4. Exclude `refs/heads/gh-readonly-queue/master/*` from unrelated broad
   branch-lifecycle rulesets, or provide a suitable queue bypass, so GitHub can
   create, update, and delete its temporary refs.

Azure CI must honor the YAML branch filters, not an override that includes
queue refs.

Keep `PR_CHECKS` in `.github/scripts/merge_readiness.py` synchronized with
future changes to the mandatory PR policy. This is aggregate enforcement:
the original individual required-status settings must be replaced, not retained.

When adding Bazel jobs, also update `queue-validation.needs` in
`.github/workflows/bazel.yml` so the queue gate still requires all of them.

Recommended queue status-check timeout: **180 minutes**.
