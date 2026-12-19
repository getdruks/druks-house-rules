from importlib.metadata import version
from pathlib import Path

from druks.sandbox import Sandbox
from druks.services.github import Github
from druks.workflows import Workflow
from druks.workspaces import RepoWorkspace

from .config import FILENAME
from .models import Check


class HouseRules(Workflow):
    subject = Check
    # The script holds the version, so a new release builds a new sandbox template.
    sandbox = Sandbox(
        setup="sandboxes/check.sh",
        script=(Path(__file__).parent / "sandboxes/check.sh")
        .read_text()
        .replace("{version}", version("druks-house-rules")),
    )
    workspace_class = RepoWorkspace

    async def run(self) -> None:
        check = await self.subject
        result = await self.exec(
            [
                "druks-house-rules",
                "check",
                "--json",
                "--base",
                f"origin/{check.base_branch}",
                "--pr-title",
                check.title,
                "--pr-body",
                check.body,
            ]
        )
        report = check.report(result)
        await (await Github.get_client(check.repo)).post_check_run(
            check.repo,
            head_sha=check.head_sha,
            name="druks-house-rules",
            status="completed",
            **report,
        )
        await check.conclude(report["conclusion"])

    @classmethod
    async def dispatch(
        cls,
        *,
        repo: str,
        pr_number: int,
        head_sha: str,
        base_branch: str,
        title: str,
        body: str,
    ) -> None:
        # A head without the config has no rules to hold, so it starts no sandbox.
        github = await Github.get_client(repo)
        if not await github.get_file_content(repo, FILENAME, ref=head_sha):
            return
        check = await Check.get_or_none(
            repo=repo,
            pr_number=pr_number,
            head_sha=head_sha,
            base_branch=base_branch,
            title=title,
            body=body,
        )
        if not check:
            check = await Check.create(
                repo=repo,
                pr_number=pr_number,
                head_sha=head_sha,
                base_branch=base_branch,
                title=title,
                body=body,
            )
        if not check.conclusion:
            await cls.start(subject=check)
