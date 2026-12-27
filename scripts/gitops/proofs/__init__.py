"""Live proofs of the limits of Argo CD (SHOP-087, docs/SECURITY.md 16.1): scripts/cluster.sh argocd proofs --local REF.

They need the application deployed from a commit of this computer, never from `main`, because they commit changes to a
throwaway copy of the repository and let Argo CD deploy them. At the end the cluster runs the given commit again."""

from __future__ import annotations

from cluster_proofs.core import Report, Target

from .. import admission, verify
from ..source import LOCAL_REPOSITORY, Refused, Source
from . import attempts, isolation, limits, rights
from .commits import Commits


def prove(target: Target, source: Source) -> Report:
    if source.url != LOCAL_REPOSITORY:
        raise Refused("the proofs change what is deployed, so they need a test source: --local REF")
    if found := verify.problems(target, source):
        raise Refused(f"start from a healthy cluster, scripts/cluster.sh argocd install --local REF: {'; '.join(found[:3])}")
    report = Report()
    rights.prove(target, report)
    limits.prove(target, report)
    try:
        # The way of an approved change: first its line in the rules, then the commit. No commit could add the line.
        admission.apply(target, admission.text({limits.NAME: limits.SPEC}))
        with Commits(target, source.commit) as commits:
            attempts.prove(target, report, commits)
            isolation.prove(target, report, commits)
    finally:
        admission.apply(target)
    left = verify.problems(target, source)
    report.add("clean up", "the cluster runs the given commit again", not left, "; ".join(left[:3]))
    return report
