from druks.signals import subscribe

from .workflows import HouseRules


@subscribe("github.pr_opened")
@subscribe("github.pr_synchronized")
@subscribe("github.pr_edited")
@subscribe("github.pr_ready_for_review")
async def pull_request_head_gets_checked(
    *,
    repo: str,
    pr_number: int,
    head_sha: str,
    base_branch: str,
    title: str,
    body: str,
    **_: object,
) -> None:
    await HouseRules.dispatch(
        repo=repo,
        pr_number=pr_number,
        head_sha=head_sha,
        base_branch=base_branch,
        title=title,
        body=body,
    )
