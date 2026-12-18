import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.publish_strategy_update import CONTENT, RELEASE_REF, REPORT, TARGET_REF, publish

BRANCH = TARGET_REF.rsplit("/", 1)[-1]


class StrategyAutoPublishTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.remote = self.root / "remote.git"
        self.checkout = self.root / "checkout"
        self.data = self.checkout / "data"
        self.data.mkdir(parents=True)
        self.candidate = self.root / "candidate"
        self.candidate.mkdir()
        self.git("init", "--bare", "--initial-branch=main", str(self.remote))
        self.git("init", "--initial-branch=main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        for file in CONTENT:
            (self.data / file).write_text("old")
            (self.candidate / file).write_text("new")
        (self.candidate / REPORT).write_text(json.dumps({"run": 1}))
        self.git("add", "data")
        self.git("commit", "-m", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.git("branch", "investment-score-v2.6.2")
        self.git("branch", BRANCH)
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "--all", "origin")
        self.git("switch", "--detach", self.base)
        verifier = patch("scripts.publish_strategy_update.verify", return_value={"through": "2026-12-11"})
        self.verify = verifier.start()
        self.addCleanup(verifier.stop)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.checkout, text=True,
                                       stderr=subprocess.DEVNULL).strip()

    def tip(self, ref):
        return self.git("ls-remote", "origin", ref).split()[0]

    def test_atomic_commit_only_on_v270_and_noop(self):
        first = publish(self.candidate, self.checkout, self.base)
        head = first["head"]
        self.assertEqual(first["result"], "PUBLISHED")
        self.assertEqual(self.tip(TARGET_REF), head)
        self.assertEqual(self.tip("refs/heads/main"), self.base)
        self.assertEqual(self.tip("refs/heads/investment-score-v2.6.2"), self.base)
        self.assertEqual(self.git("rev-parse", f"{head}^"), self.base)
        paths = self.git("diff", "--name-only", self.base, head).splitlines()
        self.assertEqual(set(paths), {f"data/{file}" for file in (*CONTENT, REPORT)})

        (self.candidate / REPORT).write_text(json.dumps({"run": 2}))
        duplicate = publish(self.candidate, self.checkout, head)
        self.assertEqual(duplicate["result"], "UNCHANGED")
        self.assertEqual(self.tip(TARGET_REF), head)

    def test_v271_writes_only_release_branch(self):
        self.git("branch", RELEASE_REF.rsplit("/", 1)[-1])
        self.git("push", "origin", RELEASE_REF)
        result = publish(self.candidate, self.checkout, self.base, target_ref=RELEASE_REF)
        self.assertEqual(self.tip(RELEASE_REF), result["head"])
        for branch in (TARGET_REF, "refs/heads/main", "refs/heads/investment-score-v2.6.2"):
            self.assertEqual(self.tip(branch), self.base)
        with self.assertRaisesRegex(ValueError, "Unexpected publication target"):
            publish(self.candidate, self.checkout, result["head"], target_ref="refs/heads/main")

    def test_rejected_verification_does_not_touch_branch(self):
        self.verify.side_effect = ValueError("corrupted candidate")
        with self.assertRaisesRegex(ValueError, "corrupted"):
            publish(self.candidate, self.checkout, self.base)
        self.assertEqual(self.tip(TARGET_REF), self.base)
        self.assertFalse(self.git("status", "--porcelain"))

    def test_wrong_checkout_and_remote_base_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "recorded base"):
            publish(self.candidate, self.checkout, "a" * 40)
        self.git("commit", "--allow-empty", "-m", "concurrent")
        self.git("push", "origin", f"HEAD:{TARGET_REF}")
        competing = self.git("rev-parse", "HEAD")
        self.git("switch", "--detach", self.base)
        with self.assertRaisesRegex(ValueError, "Remote target branch changed"):
            publish(self.candidate, self.checkout, self.base)
        self.assertEqual(self.tip(TARGET_REF), competing)

    def test_lease_rejects_concurrent_change_after_fetch(self):
        self.git("commit", "--allow-empty", "-m", "competing commit")
        competing = self.git("rev-parse", "HEAD")
        self.git("switch", "--detach", self.base)
        repo = self.checkout
        real_copy = shutil.copyfile

        def concurrent_copy(src, dst):
            if src.name == CONTENT[0]:
                self.git("push", "origin", f"{competing}:{TARGET_REF}")
            return real_copy(src, dst)

        with patch("scripts.publish_strategy_update.shutil.copyfile", side_effect=concurrent_copy):
            with self.assertRaises(subprocess.CalledProcessError):
                publish(self.candidate, repo, self.base)
        self.assertEqual(self.tip(TARGET_REF), competing)
