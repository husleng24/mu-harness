"""Public isolated CLI contract. No guest, credentials or network needed."""
import base64
import builtins
from contextlib import redirect_stdout
import errno
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

BINARY = Path(sys.argv.pop(1)).resolve()
RUNTIME = Path(__file__).resolve().parents[2] / "app/runtime"
sys.path.insert(0, str(RUNTIME))
import client


class Cleanup(unittest.TestCase):
    base = dict(ok=True, exit=125, reason="prepare_failed")
    details = dict(empty=True, removed=True, unmounted=True, errors=[])

    def accepted(self, facts, size=0):
        # Exercise the real emitter. Extra fields can share names with
        # function parameters and must survive the wire round trip.
        raw = (b"CLEAN " + client.encoded(facts)).ljust(size)
        with io.TextIOWrapper(io.BytesIO()) as output, redirect_stdout(output):
            self.assertEqual(client.cleanup(raw), facts)
            self.assertEqual(output.buffer.getvalue().splitlines(), [b"!cleanup " + client.encoded(facts)])

    def rejected(self, raw):
        with patch.object(client, "emit") as output:
            with self.assertRaises(client.Stopped):
                client.cleanup(raw)
            output.assert_not_called()

    def test_every_cleanup_flag_and_errors_contribute_to_ok(self):
        self.accepted(dict(self.base, name="lease"), 8191)
        self.accepted(dict(self.base, ok=False, exit=-9, reason="deadline", name="lease"))
        for empty, removed, unmounted, errors in itertools.product(
                (False, True), (False, True), (False, True), ([], ["drain", "workspace"])):
            facts = dict(self.base, ok=empty and removed and unmounted and not errors,
                         empty=empty, removed=removed, unmounted=unmounted, errors=errors,
                         name="lease", extra={"cpu_usec": None})
            self.accepted(facts)
            self.rejected(b"CLEAN " + client.encoded(dict(facts, ok=not facts["ok"])))

    def test_partial_or_ambiguous_receipts_never_reach_the_terminal(self):
        facts = dict(self.base, **self.details)
        for key in self.details:
            self.rejected(b"CLEAN " + client.encoded({k: v for k, v in facts.items() if k != key}))
            self.rejected(b"CLEAN " + client.encoded({**self.base, key: facts[key]}))
        for key, value in (("ok", 1), ("exit", False), ("reason", 2), ("empty", 1),
                           ("removed", "true"), ("unmounted", None), ("errors", {}),
                           ("errors", "drain"), ("errors", ["drain", False])):
            self.rejected(b"CLEAN " + client.encoded({**facts, key: value}))
        valid = b"CLEAN " + client.encoded(facts)
        for frame in (b"BAD " + valid, valid.ljust(8192), valid[:-1], valid[:-1] + b',"ok":true}',
                      valid[:-1] + b',"more":[{"a":3,"a":4}]}'):
            self.rejected(frame)


class Isolated(unittest.TestCase):
    def setUp(self):
        # Match the guest lease even when the developer uses a group-writable umask.
        self.addCleanup(os.umask, os.umask(0o077))

    def test_only_an_isolated_upload_selects_native_in_the_worker(self):
        import isolated
        import relay
        for autonomous in (False, True):
            with self.subTest(autonomous=autonomous), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                _, task = isolated.options(["--offline", "--", "inspect"])
                spec = dict(build=True, files=[["code", True]])
                if autonomous:
                    spec["isolated"] = True
                else:
                    task.update(model="local", keep=2)
                body = client.encoded(dict(task=task, spec=spec, contents=["b2s="]))
                header = b"a" * 32 + b" " + hashlib.sha256(body).hexdigest().encode() + b"\n"
                stream = io.BytesIO(header + base64.b64encode(zlib.compress(body)) + b"\n\n")
                with patch.object(relay, "Path", lambda p: root / p.lstrip("/")), \
                        patch.object(sys, "stdin", io.TextIOWrapper(stream)), patch.object(relay, "put"):
                    _, _, argv = relay.inputs(True)
                self.assertEqual((root / "lease/source/code").read_bytes(), b"ok")
                if autonomous:
                    self.assertIn("--isolated", argv)
                    self.assertEqual(argv[argv.index("--memory") + 1], "native")
                    self.assertNotIn("--memory-keep-groups", argv)
                else:
                    self.assertNotIn("--isolated", argv)
                    self.assertNotIn("--memory", argv)
                    self.assertEqual(argv[argv.index("--memory-keep-groups") + 1], "2")

    def test_isolated_sample_is_the_observation_published_for_this_request(self):
        from relay import Versions
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            versions = Versions(root)
            original = versions.begin(3, "bash")
            with self.assertRaises(ValueError):
                versions.begin(4, "bash")
            with self.assertRaises(ValueError):
                versions.sample(4)
            (root / "a").write_text("changed")
            sample = versions.sample(3)
            self.assertIs(sample["before_equals_after"], False)
            self.assertNotEqual(sample["version"], original["version"])
            with self.assertRaises(ValueError):
                versions.sample(3)
            with self.assertRaises(ValueError):
                versions.observed(4, json.dumps({"workspace": sample}))
            with self.assertRaises(ValueError):
                versions.observed(3, '{"workspace":null}')
            with patch.object(versions, "snapshot", side_effect=AssertionError("second scan")):
                event = versions.observed(3, json.dumps({"workspace": sample}))
            self.assertEqual(event["changed"], ["a"])
            self.assertEqual(sample["revision"], event["revision"])
            self.assertEqual(sample["version"], event["version"])
            with self.assertRaises(ValueError):
                versions.observed(3, "{}")
            versions.begin(5, "bash")
            self.assertIs(versions.sample(5)["before_equals_after"], True)

    def test_only_published_prior_tree_survives_a_later_unreviewable_change(self):
        from relay import Versions
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "a"
            source.write_bytes(b"old")
            source.chmod(0o600)
            versions = Versions(root)

            def publish(request):
                receipt = versions.sample(request)
                return versions.observed(request, json.dumps(dict(workspace=receipt)))

            versions.begin(1, "apply_edits")
            source.write_bytes(b"new")
            edited = publish(1)
            self.assertIsNone(versions.previous)
            versions.begin(2, "bash")
            (root / "extra").write_bytes(b"\0")
            receipt = versions.sample(2)
            with self.assertRaises(ValueError):
                versions.observed(2, '{"workspace":null}')
            self.assertIsNone(versions.previous)
            versions.observed(2, json.dumps(dict(workspace=receipt)))
            versions.begin(3, "bash")
            publish(3)
            self.assertEqual(versions.previous, dict(revision=1, version=edited["version"], delta={"a": "bmV3"}))

            versions.begin(4, "bash")
            source.write_bytes(b"old")
            (root / "extra").unlink()
            publish(4)
            versions.begin(5, "bash")
            source.write_bytes(b"\0")
            publish(5)
            self.assertIsNone(versions.previous)

    def test_prior_capture_never_truncates_a_tree_to_fit(self):
        from relay import Versions
        for size in (262144, 262145):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                versions = Versions(root)
                versions.begin(1, "bash")
                for name, contents in (("a", b"x" * (size - 1)), ("b", b"y")):
                    (root / name).write_bytes(contents)
                    (root / name).chmod(0o600)
                versions.observed(1, json.dumps(dict(workspace=versions.sample(1))))
                versions.begin(2, "bash")
                (root / ".cache").mkdir()
                versions.observed(2, json.dumps(dict(workspace=versions.sample(2))))
                if size == 262144:
                    self.assertEqual(set(versions.previous["delta"]), {"a", "b"})
                else:
                    self.assertNotIn("delta", versions.previous)
                    self.assertIn("256 KiB", versions.previous["error"])

    def test_sample_distinguishes_unknown_from_equal_and_changed(self):
        from relay import Versions
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            versions = Versions(root)
            first = versions.begin(1, "bash")
            link = root / "link"
            link.symlink_to("absent")
            for number in (1, 2):
                if number == 2:
                    versions.begin(number, "bash")
                    link.unlink()
                sample = versions.sample(number)
                self.assertIsNone(sample["before_equals_after"])
                if number == 1:
                    self.assertIsNone(sample["version"])
                    self.assertIn("link", sample["version_error"])
                else:
                    self.assertEqual(first["version"], sample["version"])
                    self.assertGreater(sample["revision"], first["revision"])
                versions.observed(number, json.dumps({"workspace": sample}))
            versions.begin(3, "bash")
            with self.assertRaises(ValueError):
                versions.observed(3, '{"exit_code":0}')
            self.assertEqual(versions.observed(3, "preflight failed")["version"], first["version"])
            versions.begin(4, "read_job")
            with self.assertRaises(ValueError):
                versions.sample(4)
            self.assertEqual(versions.observed(4, "{}")["version"], first["version"])

    def test_unsupported_candidate_names_and_modes_are_visible_before_review(self):
        from relay import Versions
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source"
            source.write_text("before")
            source.chmod(0o600)
            versions = Versions(root)
            original = versions.snapshot()
            source.chmod(0o644)
            self.assertEqual(original, versions.snapshot())
            for invalid in (".pytest_cache", "-build", "sp ace"):
                (root / invalid).mkdir()
                issue = versions.snapshot()
                self.assertIsNone(issue["version"])
                self.assertIn(invalid, issue["version_error"])
                (root / invalid).rmdir()
                self.assertEqual(original["version"], versions.snapshot()["version"])
            source.chmod(0o755)
            issue = versions.snapshot()
            self.assertIsNone(issue["version"])
            self.assertIn("0755", issue["version_error"])
            source.chmod(0o600)
            self.assertEqual(original["version"], versions.snapshot()["version"])

    def test_candidate_limits_apply_to_the_full_relative_path(self):
        from relay import Versions
        for valid, invalid, reason in (
            ("d/" * 11 + "f", "d/" * 12 + "f", "12-component"),
            ("src/" + "a" * 251, "src/" + "a" * 249 + "中", "255-byte"),
        ):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                versions = Versions(root)
                (root / valid).parent.mkdir(parents=True)
                (root / valid).touch()
                self.assertIsNotNone(versions.snapshot()["version"])
                (root / invalid).parent.mkdir(parents=True, exist_ok=True)
                (root / invalid).touch()
                issue = versions.snapshot()
                self.assertIsNone(issue["version"])
                self.assertIn(invalid, issue["version_error"])
                self.assertIn(reason, issue["version_error"])

    def test_same_metadata_cannot_hide_a_nested_edit_or_drift(self):
        from relay import Versions

        def write(item, content):
            item.write_bytes(content)
            os.utime(item, (1000000000, 1000000000))

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            left, right = root / "left/file", root / "right/file"
            for item in (left, right):
                item.parent.mkdir()
                write(item, b"a")
            versions = Versions(root)
            versions.begin(1, "bash")
            write(right, b"b")
            sample = versions.sample(1)
            event = versions.observed(1, json.dumps({"workspace": sample}))
            self.assertEqual(event["changed"], ["right/file"])
            files = {"left/file": hashlib.sha256(b"a").hexdigest(), "right/file": hashlib.sha256(b"b").hexdigest()}
            expected = hashlib.sha256(json.dumps(files, separators=(",", ":")).encode()).hexdigest()
            self.assertEqual(event["version"], expected)
            write(left, b"b")
            with self.assertRaises(ValueError):
                versions.begin(2, "bash")

    def test_deep_escaped_diagnostic_fits_the_preflighted_sample(self):
        from relay import Versions, compact
        with tempfile.TemporaryDirectory() as folder:
            versions = Versions(Path(folder))
            versions.begin(1, "write_file")
            # A directory at the input limit and an opaque NAME_MAX child.
            name = "a" * 255 + "/" + "\udcff" * 255
            with patch.object(versions, "snapshot", side_effect=lambda: versions._unavailable(
                    name, "exceeds the 255-byte path limit")):
                receipt = versions.sample(1)
            self.assertIn(repr(name), receipt["version_error"])
            self.assertLessEqual(len(compact(receipt)), 4096)
            versions.observed(1, json.dumps({"workspace": receipt}))

    def test_candidate_version_tracks_partial_changes_and_retests(self):
        from relay import Versions
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "source").write_text("v1")
            versions = Versions(root)
            first = versions.snapshot()
            self.assertEqual(first["changed"], [])
            (root / "source").write_text("partially written")
            (root / "added").write_text("new")
            second = versions.snapshot()
            self.assertEqual(second["changed"], ["added", "source"])
            self.assertNotEqual(first["version"], second["version"])
            self.assertEqual(versions.snapshot()["version"], second["version"])
            (root / "added").unlink()
            (root / "source").write_text("v1")
            restored = versions.snapshot()
            self.assertEqual(restored["version"], first["version"])
            self.assertGreater(restored["revision"], first["revision"])
            (root / "link").symlink_to(root / "source")
            invalid = versions.snapshot()
            self.assertIsNone(invalid["version"])
            self.assertEqual(invalid["changed"], [])
            self.assertIn("link", invalid["version_error"])
            self.assertIn("regular file", invalid["version_error"])
            self.assertGreater(invalid["revision"], restored["revision"])
            self.assertEqual(versions.snapshot(), invalid)
            (root / "link").unlink()
            recovered = versions.snapshot()
            self.assertEqual(recovered["version"], restored["version"])
            self.assertGreater(recovered["revision"], invalid["revision"])
            self.assertNotIn("version_error", recovered)

    def test_oversized_artifact_invalidates_tests_until_removed(self):
        from relay import Versions
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source"
            source.write_text("original")
            versions = Versions(root)
            baseline = versions.snapshot()
            artifact = root / "build.o"
            with artifact.open("wb") as stream:
                stream.write(b"private artifact data")
                stream.truncate(1048577)
            invalid = versions.snapshot()
            self.assertIsNone(invalid["version"])
            self.assertGreater(invalid["revision"], baseline["revision"])
            self.assertEqual(invalid["changed"], [])
            self.assertIn("build.o", invalid["version_error"])
            self.assertIn("1048576", invalid["version_error"])
            self.assertNotIn("private artifact data", invalid["version_error"])
            source.write_text("changed during recovery")
            artifact.unlink()
            recovered = versions.snapshot()
            self.assertNotEqual(recovered["version"], baseline["version"])
            self.assertGreater(recovered["revision"], invalid["revision"])
            self.assertEqual(recovered, versions.snapshot())

    def test_unreadable_candidate_invalidates_checks_until_retested(self):
        from isolated import Evidence
        from relay import Versions
        args = '{"command":"check","cwd":".","test":true}'
        for directory in (False, True):
            with self.subTest(directory=directory), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                item = root / "output"
                if directory:
                    item.mkdir()
                else:
                    item.write_text("private")
                versions, evidence = Versions(root), Evidence()
                before = versions.snapshot()

                def check(number, state, result):
                    evidence.begin(dict(state, request=number, name="bash", arguments=args))
                    return evidence.record(dict(result, request=number, ok=True,
                        output='{"exit_code":0,"repository_settled":true}'))

                check(1, before, before)
                self.assertEqual(evidence.status("not_run"), "self_tested")
                item.chmod(0)
                try:
                    # A privileged test runner can read mode 000. Model the unprivileged guest there.
                    def open_item(path, *args, **kwargs):
                        if Path(path) == item and os.geteuid() == 0:
                            raise PermissionError(errno.EACCES, "permission denied", str(path))
                        return original(path, *args, **kwargs)

                    owner, method = (os, "scandir") if directory else (builtins, "open")
                    original = getattr(owner, method)
                    with patch.object(owner, method, open_item):
                        denied = versions.snapshot()
                        self.assertEqual(denied, versions.snapshot())
                finally:
                    item.chmod(0o700 if directory else 0o600)
                self.assertIsNone(denied["version"])
                self.assertIn("permission denied", denied["version_error"])
                self.assertIn("output", denied["version_error"])
                self.assertNotIn(str(root), denied["version_error"])
                self.assertIsNone(check(2, before, denied)["before_equals_after"])
                self.assertEqual(evidence.status("not_run"), "unverified")
                after = versions.snapshot()
                self.assertEqual(after["version"], before["version"])
                self.assertGreater(after["revision"], denied["revision"])
                self.assertGreater(denied["revision"], before["revision"])
                self.assertIsNone(check(3, denied, after)["before_equals_after"])
                self.assertEqual(evidence.status("not_run"), "unverified")
                check(4, after, after)
                self.assertEqual(evidence.status("not_run"), "self_tested")

    def test_unavailable_lease_and_internal_errors_still_stop(self):
        from relay import Versions
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            versions = Versions(root)
            for code, path in ((errno.EACCES, root), (errno.EIO, root / 'item'),
                               (errno.EPERM, root / 'item'), (errno.EACCES, root.parent / 'other')):
                error = OSError(code, "failure", str(path))
                with self.subTest(code=code, path=path), patch("os.scandir", side_effect=error):
                    with self.assertRaises(OSError) as stopped:
                        versions.snapshot()
                    self.assertIs(stopped.exception, error)

    def test_self_tests_are_specific_to_a_revision(self):
        from isolated import Evidence
        e = Evidence()
        def command(number, revision, test, ok):
            state = dict(version=str(revision)*64, revision=revision, changed=[])
            e.begin(dict(state, request=number, name="bash",
                         arguments='{"command":"check","cwd":".","test":' + str(test).lower() + '}'))
            e.record(dict(state, request=number, ok=ok, elapsed_ms=1,
                          output='{"exit_code":0,"repository_settled":true}'))
        command(1, 0, False, True)
        self.assertEqual(e.status("not_run"), "unverified")
        command(2, 0, True, True)
        self.assertEqual(e.status("not_run"), "self_tested")
        command(3, 0, False, False)
        self.assertEqual(e.status("not_run"), "self_tested")
        command(4, 1, False, True)
        self.assertEqual(e.status("not_run"), "unverified")
        command(5, 1, True, False)
        self.assertEqual(e.status("not_run"), "failed")
        self.assertEqual(e.status("passed"), "verified")
        command(6, 1, True, True)
        self.assertEqual(e.status("not_run"), "self_tested")
        self.assertEqual(e.status("failed"), "failed")

    def test_self_tests_bind_the_log_input_and_validate_the_disclosure(self):
        from isolated import Evidence
        state = dict(version="a"*64, revision=4, changed=[])
        span = dict(job="0123456789abcdef", stream="stdout", offset=4, length=8)
        receipt = dict(span, sampled=True, prepared=True, incomplete=False, retained_from=4, end=12)

        def run(number, source, ok, disclosure):
            args = dict(cwd=".", command="check", test=True)
            if source is not None:
                args["evidence"] = source
            result = dict(exit_code=0 if ok else 1, repository_settled=True)
            if disclosure is not None:
                result["disclosure"] = disclosure
            evidence.begin(dict(state, request=number, name="bash", arguments=json.dumps(args)))
            evidence.record(dict(state, request=number, ok=ok, output=json.dumps(result)))
            return evidence.status("not_run")

        for other in (None, dict(span, job="fedcba9876543210"), dict(span, stream="stderr"),
                      dict(span, offset=3), dict(span, length=5)):
            other_receipt = dict(receipt, **other, retained_from=0) if other else None
            with self.subTest(other=other):
                evidence = Evidence()
                self.assertEqual(run(1, span, False, receipt), "failed")
                self.assertEqual(run(2, other, True, other_receipt), "failed")
                self.assertEqual(run(3, span, True, dict(receipt, end=15)), "self_tested")
                self.assertEqual(run(4, other, False, other_receipt), "failed")
                self.assertEqual(run(5, span, True, receipt), "failed")
                self.assertEqual(run(6, other, True, other_receipt), "self_tested")
        for invalid in (None, dict(receipt, job="fedcba9876543210"), dict(receipt, stream="stderr"),
                        dict(receipt, offset=5, end=13), dict(receipt, length=7),
                        dict(receipt, sampled=False), dict(receipt, prepared=False),
                        dict(receipt, incomplete=True), dict(receipt, retained_from=5),
                        dict(receipt, end=11), dict(receipt, end=1 << 64),
                        dict(receipt, retained_from=None), dict(receipt, retained_from=False)):
            with self.subTest(disclosure=invalid):
                evidence = Evidence()
                self.assertEqual(run(1, span, True, invalid), "failed")
                self.assertEqual(run(2, span, True, receipt), "self_tested")
        evidence = Evidence()
        self.assertEqual(run(1, None, True, receipt), "failed")
        self.assertEqual(run(2, None, True, None), "self_tested")

    def test_serial_transport_and_cleanup(self):
        from isolated import Evidence, WorkBudget
        nonce = "b" * 32
        request = dict(model="deepseek-flash", reasoning_effort="high", max_tokens=4096)
        task = dict(model="deepseek-flash", requests=1, tokens=4096, effort="high")
        version = dict(version="a"*64, revision=0, changed=[])
        events = [
            ("window", {}),
            ("model", request),
            ("begin", dict(version, request=2, name="bash", arguments='{"command":"test","cwd":".","test":true}')),
            ("observed", dict(version, request=2, ok=True, elapsed_ms=1,
                              output='{"repository_settled":true,"exit_code":0}')),
            ("model", request),
            ("answer", dict(answer="observed", dispatches=2)),
            ("checked", dict(version, verification="not_run")),
            ("finish", dict(ok=True, posts=2, outcome="unchanged"))]
        task.update(requests=2, timeout=120000)
        for clean, reason in ((True, "exited"), (False, "exited"), (True, "deadline")):
            data = b"MU1\nREADY\n" + b"".join(
                f"{nonce} {i} {kind} ".encode() + client.encoded(value) + b"\n"
                for i, (kind, value) in enumerate(events, 1))
            data += b"CLEAN " + client.encoded(dict(ok=clean, exit=0, reason=reason)) + b"\n"
            with patch.object(client.secrets, "token_hex", return_value=nonce), \
                    patch.object(client, "upload"), patch.object(client, "model", return_value=b"{}"), \
                    patch.object(client, "emit") as output:
                def exchange():
                    return client.execute(io.BytesIO(data), io.BytesIO(), task, {"build": True, "verify":[]},
                                          [], None, None, native=Evidence(), offline=True,
                                          budget=WorkBudget(None, verify=False, export=False))
                if clean and reason == "exited":
                    offer, _, status = exchange()
                    self.assertIsNone(offer)
                    self.assertEqual(status, "self_tested")
                    self.assertTrue(any(call.args[0].startswith(b"!observation ") for call in output.call_args_list))
                else:
                    with self.assertRaisesRegex(client.Stopped, "cleanup failed"):
                        exchange()

    def test_time_admission_preserves_review_time_and_is_not_a_new_dispatch(self):
        from isolated import WorkBudget
        with patch("isolated.time.monotonic", return_value=20) as clock:
            local = WorkBudget(None, verify=False, export=False)
            external = WorkBudget(600, verify=False, export=True)
            verified = WorkBudget(600, verify=True, export=True)
            self.assertEqual(external.work_until - verified.work_until, 180)
            self.assertLess(external.work_until, 600)
            self.assertGreater(local.work_until, 600)
            clock.return_value = external.work_until - 120.001
            self.assertTrue(external.model())
            self.assertFalse(external.action("bash", 180000))
            clock.return_value = external.work_until - 120
            self.assertFalse(external.model())
            self.assertFalse(external.action("bash", 120000))
            self.assertTrue(external.action("bash", 1000))
            self.assertTrue(external.action("apply_edits", 120000))
            clock.return_value = external.work_until
            self.assertFalse(external.action("apply_edits", 120000))
            self.assertFalse(external.action("bash", 1000))
            self.assertFalse(external.model())

    def test_development_deadline_limits_the_actual_transfer(self):
        from isolated import WorkBudget
        with patch("isolated.time.monotonic", return_value=20) as clock, \
                patch("client.time.clock_gettime_ns", return_value=987000000000), \
                patch.object(client, "flash", return_value=b"{}") as flash:
            budget = WorkBudget(None, verify=True, export=True, seconds=60)
            self.assertEqual(budget.work_ms(), 60000)
            self.assertEqual(budget.work_limit, "user")
            self.assertEqual(budget.action("bash", 180000), 60000)
            self.assertEqual(budget.action("bash", 3000), 3000)
            self.assertTrue(budget.model())
            self.assertEqual(client.dispatch(b"{}", budget, False), (b"{}", None))
            flash.assert_called_once_with(b"{}", 1047000)
            clock.return_value = 80
            self.assertFalse(budget.model())
            self.assertEqual(client.dispatch(b"{}", budget, False), (b"!transport", "time_budget"))
            self.assertEqual(flash.call_count, 1)
            clipped = WorkBudget(None, verify=True, export=False, seconds=9000)
            self.assertEqual((clipped.work_ms(), clipped.work_limit), (715000, "lease"))

    def test_only_positive_evidence_of_expiry_releases_the_hold(self):
        from isolated import FlashBudget, WorkBudget
        for frame, stop, pending in [(b"expired\n", "time_budget", "0.00000000"),
                                     (b"0\n", "transport_failure", "2.62144000")]:
            cost = FlashBudget("6", 65536)
            budget = WorkBudget(None, verify=False, export=False, cost=cost)
            with patch.object(client.sys, "stdin") as stdin, patch.object(client.sys, "stdout") as stdout:
                stdin.buffer = io.BytesIO(frame)
                stdout.buffer = io.BytesIO()
                self.assertEqual(client.dispatch(b'{"max_tokens":65536}', budget, False, max_tokens=65536),
                                 (b"!transport", stop))
                self.assertEqual(cost.report()["unresolved_cny"], pending)
                self.assertIn(b"!cost ", stdout.buffer.getvalue())

    def test_explicit_count_can_exceed_the_study_and_cost_does_not_inherit_it(self):
        from isolated import options, COUNTER_MAX, WorkBudget
        def task(*flags):
            return options([*flags, "--", "test"])[1]
        self.assertEqual(task()["requests"], 70)
        self.assertEqual(task("--requests", "90")["steps"], 810)
        self.assertEqual(task("--requests", "90", "--steps", "7")["steps"], 7)
        self.assertEqual(task("--budget-cny", "5")["steps"], COUNTER_MAX)
        self.assertEqual(task("--budget-cny", "5", "--requests", "20")["requests"], 20)
        budget = WorkBudget(None, verify=False, export=False)
        self.assertNotIn("requests_after_this", budget.snapshot(task("--budget-cny", "6")["requests"], 70))
        for key in ("requests", "steps", "work-seconds"):
            for value in ("-1", "0", "1e1", str(COUNTER_MAX+1)):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    task("--" + key, value)

    def test_unfunded_first_call_stops_before_input_selection(self):
        import isolated
        with patch.object(isolated.isolated_git, "select") as select, patch.object(client, "backend") as backend:
            with self.assertRaisesRegex(ValueError, "cost_budget requires at least 2.62144000"):
                isolated.run(client, ["--budget-cny", "2.62143999", "--", "inspect"])
            with self.assertRaisesRegex(ValueError, "cost_budget requires at least 2.09716000"):
                isolated.run(client, ["--budget-cny", "2.09715999", "--max-tokens", "auto", "--", "inspect"])
            with self.assertRaisesRegex(ValueError, "requires --budget-cny"):
                isolated.run(client, ["--max-tokens", "auto", "--", "inspect"])
            select.assert_not_called()
            backend.assert_not_called()

    def test_unknown_versions_cannot_support_a_self_test(self):
        from isolated import Evidence
        e = Evidence()
        unavailable = dict(version=None, revision=1, changed=[], version_error="link")
        e.begin(dict(unavailable, request=1, name="bash",
                     arguments='{"command":"test","cwd":".","test":true}'))
        item = e.record(dict(unavailable, request=1, ok=True,
                             output='{"exit_code":0,"repository_settled":true}'))
        self.assertIsNone(item["before_equals_after"])
        self.assertEqual(e.status("not_run"), "unverified")

    def test_time_refusal_does_not_supersede_an_executed_self_test(self):
        from isolated import Evidence
        state = dict(version="a"*64, revision=1)
        args = '{"command":"test","cwd":".","test":true}'
        for ok, expected in ((True, "self_tested"), (False, "failed")):
            evidence = Evidence()
            evidence.begin(dict(state, request=2, name="bash", arguments=args))
            result = dict(repository_settled=True, exit_code=0 if ok else 1)
            evidence.record(dict(state, request=2, ok=ok, output=json.dumps(result)))
            self.assertEqual(evidence.status("not_run"), expected)
            evidence.begin(dict(state, request=3, name="bash", arguments=args))
            evidence.record(dict(state, request=3, ok=False, output="denied", stop="time_budget"))
            self.assertEqual(evidence.status("not_run"), expected)

    def test_channel_failures_identify_the_sender_without_exposing_data(self):
        with patch.object(client.subprocess, "Popen") as popen:
            peer = popen.return_value.__enter__.return_value
            peer.stdout = io.BytesIO()
            with self.assertRaisesRegex(client.Stopped, "^model channel closed$"):
                client.model(b"{}")
        with patch.object(client.sys, "stdin") as stdin, patch.object(client.sys, "stdout"):
            stdin.buffer = io.BytesIO(b"private" * 4)
            with self.assertRaisesRegex(client.Stopped, "^model frame over limit$"):
                client.flash(b"{}", 42)
        with self.assertRaisesRegex(client.Stopped, "^guest frame incomplete$"):
            client.guest_event(io.BytesIO(b"private"))

    def test_validate_provider_bytes_before_framing(self):
        def response(raw):
            with patch.object(client.sys, "stdin") as stdin, patch.object(client.sys, "stdout") as stdout:
                stdin.buffer = io.BytesIO(str(len(raw)).encode() + b"\n" + raw)
                stdout.buffer = io.BytesIO()
                reply = client.flash(b'{"model":"deepseek-flash"}', 42)
                self.assertEqual(stdout.buffer.getvalue(), b'@42 {"model":"deepseek-flash"}\n')
                return reply
        self.assertEqual(response(b'{\r\n"x": 1, "x": 2}'), b'{  "x": 1, "x": 2}')
        with self.assertRaisesRegex(client.TransferFailed, "invalid provider response"):
            response(b'{"x":"bad\nvalue"}')

    def test_transport_stop_is_terminal_without_reading_a_response_body(self):
        with patch.object(client.sys, "stdin") as stdin, patch.object(client.sys, "stdout") as stdout:
            stdin.buffer = io.BytesIO(b"0\nprivate")
            stdout.buffer = io.BytesIO()
            with self.assertRaisesRegex(client.Stopped, "^model transport failed$"):
                client.flash(b"{}", 42)
            self.assertEqual(stdin.buffer.read(), b"private")
            self.assertEqual(stdout.buffer.getvalue(), b"@42 {}\n")

    def test_guest_payload_alignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp)/"image"
            image.write_bytes(b"abcde")
            stream = io.BytesIO()
            client.initrd(stream, image, b"selected")
            self.assertEqual(stream.read(14), b"abcde\0\0\0" + b"070701")

    def test_preview_uses_the_selected_snapshot_without_running_a_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "project"
            target = root.parent / "result.patch"
            (root / "src").mkdir(parents=True)
            env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": "/dev/null"}
            subprocess.run(["git", "init", "-q", "--template="], cwd=root, check=True, env=env)
            (root / "src/code").write_bytes(b"staged\n")
            (root / "AGENTS.md").write_bytes(b"private rules\n")
            (root / "other").touch()
            subprocess.run(["git", "add", "."], cwd=root, check=True, env=env)
            (root / "src/code").write_bytes(b"private content\n")
            (root / "src/ignored").touch()
            (root / "extra").write_bytes(b"\0")

            def run(*flags, task="private task"):
                return subprocess.run([BINARY, "run", "--runtime", "isolated", "--deployment", RUNTIME,
                                       "--workspace", root, *flags, "--", task], cwd=root, capture_output=True,
                                      text=True, env=env, timeout=15)

            result = run("--path", "src", "--preview-inputs", "--add", "extra", "--budget-cny", "1",
                         "--requests", "2", "--verify", "exit 9", "--output", target)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
            line, = result.stderr.splitlines()
            self.assertTrue(line.startswith("preview "))
            self.assertNotIn("private", line)
            self.assertNotIn("exit 9", line)
            preview = json.loads(line[8:])
            self.assertEqual(set(preview), {"files", "inputs"})
            self.assertEqual(preview["files"], [["AGENTS.md", True], ["extra", False], ["src/code", True]])
            self.assertEqual(preview["inputs"]["added"], ["extra"])
            self.assertEqual(preview["inputs"]["dependencies"], ["extra"])
            self.assertFalse(target.exists())
            rejected = run("--preview-inputs", "--path", "absent")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("absent", rejected.stderr)
            self.assertNotIn("preview ", rejected.stderr)
            # Literal values must not bypass the ordinary key check.
            self.assertIn("MU_DEEPSEEK_API_KEY", run("--verify", "--preview-inputs").stderr)
            self.assertIn("MU_DEEPSEEK_API_KEY", run(task="--preview-inputs").stderr)

    def test_preview_cannot_be_dispatched_as_an_ordinary_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            deployment = Path(tmp).resolve()
            # An old parser may consume the delimiter as an unknown option's
            # value, then start a task and display its private arguments.
            (deployment / "client.py").write_text(
                "import sys\n"
                "if sys.argv[1] != 'isolated': sys.exit(1)\n"
                "print('!start ' + repr(sys.argv[2:]))\nprint('=closed')\n")

            def run(*args):
                return subprocess.run([BINARY, "run", "--runtime", "isolated", "--deployment", deployment, *args],
                                      cwd=RUNTIME, capture_output=True, env={"PATH": "/usr/bin:/bin"}, timeout=15)

            ordinary = run("--offline", "--verify", "--preview-inputs", "--", "--preview-inputs")
            self.assertEqual(ordinary.returncode, 0)
            self.assertIn(b"start ", ordinary.stderr)
            self.assertEqual(ordinary.stderr.count(b"--preview-inputs"), 2)
            for flags in ([], ["--offline"]):
                with self.subTest(flags=flags):
                    result = run(*flags, "--verify", "private check", "--preview-inputs", "--", "private task")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn(b"start ", result.stdout + result.stderr)
                    self.assertNotIn(b"private check", result.stdout + result.stderr)
                    self.assertNotIn(b"private task", result.stdout + result.stderr)

    def test_verifier_rejected_before_deployment(self):
        # A missing deployment distinguishes a valid selection from a usage
        # error without booting a VM or using a model credential.
        with tempfile.TemporaryDirectory() as tmp:
            def select(*flags):
                return subprocess.run([BINARY, "run", "--runtime", "isolated", "--deployment", tmp,
                                       "--offline", *flags, "--", "inspect"], cwd=tmp, capture_output=True,
                                      text=True, env={"PATH": "/usr/bin:/bin"})

            for flags in (("--on-model-failure", ""), ("--on-model-failure", "é" * 8192 + "x"),
                          ("--verify", ""), ("--expected", ""),
                          ("--verify", "true", "--expected", "é" * 1024 + "x")):
                with self.subTest(flags=flags[:2]):
                    result = select(*flags)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(flags[-2], result.stderr)
            for expected in ("", "é" * 1024):
                result = select("--expected", expected, "--verify", "true")
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("deployment unavailable", result.stderr)
            result = select("--requests", "71", "--budget-cny", "3.0", "--work-seconds", "60")
            self.assertEqual(result.returncode, 1)
            self.assertIn("deployment unavailable", result.stderr)
            for bad in ("-1", "0", "1x", "1" * 30):
                self.assertEqual(select("--requests", bad).returncode, 2)

    def test_require_separate_deployment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            result = subprocess.run([BINARY, "run", "--runtime", "isolated", "--deployment", root,
                                     "--workspace", ".", "--provider", "deepseek", "--model", "deepseek-flash",
                                     "--reasoning-effort", "high", "--", "inspect"],
                                    capture_output=True, text=True, cwd=root, env={"PATH":"/usr/bin:/bin"})
            self.assertEqual(result.returncode, 1)
            self.assertIn("deployment unavailable", result.stderr)
            self.assertEqual(list(root.iterdir()), [])


class FlashAccounting(unittest.TestCase):
    def test_auto_uses_whole_tokens_and_never_borrows_the_input_reserve(self):
        from isolated import FlashBudget
        budget = FlashBudget("2.62144000", 65536, adaptive=True)
        self.assertEqual(budget.snapshot()["max_tokens"], 65536)
        budget.reserve(65536)
        budget.settle(b'{"usage":{"prompt_tokens":1,"completion_tokens":0}}')
        self.assertEqual(budget.snapshot(), dict(remaining_cny="2.62143800", reservation_cny="2.62143200",
                                                 max_tokens=65535))
        budget.reserve(65535)
        budget.unsent()
        self.assertEqual(budget.max_tokens, 65535)
        budget.reserve(65535)
        with self.assertRaises(ValueError):
            budget.settle(b'{"usage":{"prompt_tokens":1,"completion_tokens":65536}}')
        self.assertEqual(budget.report()["unresolved_cny"], "2.62143200")
        self.assertEqual(budget.report()["remaining_cny"], "0.00000600")
        self.assertFalse(budget.available())

        budget = FlashBudget("2.09716", 65536, adaptive=True)
        self.assertEqual(budget.max_tokens, 1)
        for invalid in (None, True, 1.0, 0, 2, 65536):
            with self.assertRaisesRegex(ValueError, "output limit"):
                budget.reserve(invalid)
        budget.reserve(1)
        budget.settle(b'{"usage":{"prompt_tokens":1048576,"completion_tokens":1}}')
        self.assertEqual(budget.report()["remaining_cny"], "0.00000000")
        self.assertFalse(budget.available())

    def test_exact_reservation_and_release(self):
        from isolated import FlashBudget
        for value in ("", "0", "-1", "+2", "1e1", " 3", "3.", "0.000000001", "NaN", "４",
                      "184467440737.09551616"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                FlashBudget(value, 65536)
        with self.assertRaises(ValueError):
            FlashBudget("3", -1)
        self.assertEqual(FlashBudget("184467440737.09551615", 1).report()["budget_cny"], "184467440737.09551615")
        short = FlashBudget("2.62143999", 65536)
        self.assertFalse(short.available())
        with self.assertRaises(ValueError):
            short.reserve(65536)
        # Two hit tokens, six misses and three generated tokens cost exactly 0.00003608.
        budget = FlashBudget("2.62147608", 65536)
        measured = dict(prompt_tokens=8, completion_tokens=3, total_tokens=11,
                        prompt_cache_hit_tokens=2, prompt_cache_miss_tokens=6)
        response = json.dumps(dict(usage=measured)).encode()
        with self.assertRaises(ValueError):
            budget.settle(response)
        budget.reserve(65536)
        self.assertFalse(budget.available())
        with self.assertRaises(ValueError):
            budget.reserve(65536)
        budget.settle(response)
        self.assertEqual(budget.report()["spent_cny"], "0.00003608")
        self.assertEqual(budget.snapshot(), dict(remaining_cny="2.62144000", reservation_cny="2.62144000"))
        budget.reserve(65536)
        # No cache split is charged at the miss rate.
        budget.settle(b'{"usage":{"prompt_tokens":1,"completion_tokens":0}}')
        self.assertEqual(budget.report(), dict(budget_cny="2.62147608", spent_cny="0.00003808",
                                               remaining_cny="2.62143800", reservation_cny="2.62144000",
                                               unresolved_cny="0.00000000"))
        self.assertFalse(budget.available())

    def test_ambiguous_usage_blocks_more_work_even_with_funds_left(self):
        from isolated import FlashBudget
        valid = dict(prompt_tokens=1, completion_tokens=1)
        replies = [b'{}', b'null', b'{"usage":[]}', b'{', b'{"usage":{"prompt_tokens":1}}',
                   b'{"usage":{},"usage":{"prompt_tokens":1,"completion_tokens":1}}',
                   b'{"usage":{"prompt_tokens":1,"completion_tokens":1,"completion_tokens":2}}']
        for override in [dict(prompt_tokens=True), dict(prompt_tokens=0), dict(prompt_tokens=1048577),
                         dict(completion_tokens=-1),
                         dict(completion_tokens=1.0), dict(completion_tokens=4097), dict(total_tokens=3),
                         dict(prompt_cache_hit_tokens=1), dict(prompt_cache_miss_tokens=1),
                         dict(prompt_cache_hit_tokens=1, prompt_cache_miss_tokens=1)]:
            replies.append(json.dumps(dict(usage=dict(valid, **override))).encode())
        for reply in replies:
            with self.subTest(reply=reply):
                budget = FlashBudget("10", 4096)
                budget.reserve(4096)
                with self.assertRaises(ValueError):
                    budget.settle(reply)
                self.assertEqual(budget.report()["unresolved_cny"], "2.12992000")
                self.assertEqual(budget.report()["remaining_cny"], "7.87008000")
                self.assertEqual(budget.report()["spent_cny"], "0.00000000")
                self.assertFalse(budget.available())
                with self.assertRaises(ValueError):
                    budget.settle(json.dumps(dict(usage=valid)).encode())


class BudgetProtocol(unittest.TestCase):
    """Drive the real controller with an in-memory guest and a single model call."""

    window = ("window", {})
    model = ("model", dict(model="deepseek-flash", reasoning_effort="high", max_tokens=4096))
    initial = dict(version="a"*64, revision=0, changed=[])
    command = ("begin", dict(initial, request=3, name="bash", arguments='{"command":"build","cwd":"."}'))
    exhausted = ("exhausted", dict(stop="time_budget", dispatches=1))

    def exchange(self, events, remaining=120, timeout=120000, followup=None, posts=1,
                 cost=None, response=b"{}", cleanup=None):
        from isolated import Evidence, WorkBudget
        nonce = "c"*32
        task = dict(model="deepseek-flash", requests=2, tokens=4096, effort="high", timeout=timeout)
        data = b"MU1\nREADY\n" + b"".join(
            f"{nonce} {i} {kind} ".encode() + client.encoded(value) + b"\n"
            for i, (kind, value) in enumerate([self.window, self.model, *events], 1))
        data += b"CLEAN " + client.encoded(cleanup or dict(ok=True, exit=0, reason="exited")) + b"\n"
        writer = io.BytesIO()
        with patch("isolated.time.monotonic", return_value=0) as clock, \
                patch.object(client.secrets, "token_hex", return_value=nonce), \
                patch.object(client, "upload"), patch.object(client, "notify") as notify:
            budget = WorkBudget(600, verify=False, export=True, cost=cost)
            clock.return_value = budget.work_until - 140

            def reply(body):
                clock.return_value = budget.work_until - remaining
                return response

            with patch.object(client, "model", side_effect=reply) as model:
                try:
                    spec = {"build": True, "verify": [], "previous_evidence": True}
                    if followup:
                        spec["on_model_failure"] = followup
                    result = client.execute(io.BytesIO(data), writer, task, spec,
                                            [], None, None, native=Evidence(), offline=True, budget=budget)
                finally:
                    self.assertEqual(model.call_count, posts)
                    for call in model.call_args_list:
                        self.assertEqual(call.args, (client.encoded(self.model[1]),))
                    self.assertFalse(any(c.args[0] == "answer" for c in notify.call_args_list))
                    self.assertNotIn("private_after_image", repr(notify.call_args_list))
        replies = [line.split(b" ", 2)[2] for line in writer.getvalue().splitlines()[1:]]
        self.assertEqual(json.loads(replies[0][3:])["requests_after_this"], 1)
        self.assertEqual(json.loads(replies[0][3:])["work_ms"], 140000)
        self.grants = [json.loads(line[3:]) for line in replies if line.startswith(b"ok ")]
        for i, line in enumerate(replies):
            if line.startswith(b"ok "):
                replies[i] = b"ok"
        return result, replies, [c.kwargs for c in notify.call_args_list if c.args[0] == "observation"]

    def test_worker_cannot_ignore_the_current_output_grant(self):
        from isolated import FlashBudget, WorkBudget
        cost = FlashBudget("2.12991999", 4096, adaptive=True)
        self.assertEqual(cost.max_tokens, 4095)
        with self.assertRaisesRegex(ValueError, "output limit"):
            self.exchange([], cost=cost, posts=0)
        # A partially upgraded deployment must not spend against a hold
        # without communicating the request's actual output limit.
        budget = WorkBudget(None, verify=False, export=False, cost=cost)
        with patch.object(client, "model") as model:
            with self.assertRaisesRegex(ValueError, "output limit"):
                client.dispatch(b'{"max_tokens":4096}', budget, True)
            model.assert_not_called()
        self.assertTrue(cost.available())

    def test_conflicting_wire_limits_are_rejected_before_transfer(self):
        from isolated import FlashBudget
        cost = FlashBudget("2.12992", 4096, adaptive=True)
        encode = client.encoded

        def ambiguous(data):
            if data is self.model[1]:
                return b'{"max_tokens":65536,' + encode(data)[1:]
            return encode(data)

        with patch.object(client, "encoded", ambiguous), self.assertRaisesRegex(client.Stopped, "duplicate guest"):
            self.exchange([], cost=cost, posts=0)
        self.assertTrue(cost.available())

    def test_cost_exhaustion_preserves_review_and_never_authorizes_more_transfers(self):
        from isolated import FlashBudget
        checked = ("checked", dict(self.initial, verification="not_run"))
        finish = ("finish", dict(ok=True, posts=1, outcome="unchanged"))
        usage = b'{"usage":{"prompt_tokens":1,"completion_tokens":2}}'
        for stop in ("cost_budget", "time_budget"):
            events = [self.window, ("exhausted", dict(stop=stop, dispatches=1)), checked, finish]
            cost = FlashBudget("2.12992000", 4096)
            if stop == "time_budget":
                with self.assertRaisesRegex(client.Stopped, "budget mismatch"):
                    self.exchange(events, 180, cost=cost, response=usage)
                continue
            result, replies, _ = self.exchange(events, 180, cost=cost, response=usage)
            self.assertEqual(result[1]["stop"], "cost_budget")
            self.assertEqual(replies[2], b"cost_budget")
            self.assertEqual(self.grants[0]["remaining_cny"], "2.12992000")
            self.assertEqual(cost.report()["spent_cny"], "0.00001800")
        with self.assertRaisesRegex(client.Stopped, "dispatch mismatch"):
            self.exchange([self.window, self.model], 180, cost=FlashBudget("2.12992", 4096), response=usage)

    def test_unresolved_transfer_cannot_authorize_a_fresh_run(self):
        from isolated import FlashBudget
        cost = FlashBudget("6", 4096)
        failure = dict(run=1, request=1, dispatches=1, code="transport", can_continue=True)
        result, replies, _ = self.exchange([
            ("model_failure", failure), ("checked", dict(self.initial, verification="not_run")),
            ("finish", dict(ok=True, posts=1, outcome="unchanged"))], 180, cost=cost, followup="continue")
        self.assertEqual(replies[1:3], [b"!transport", b"review"])
        self.assertEqual(result[1]["stop"], "usage_unresolved")
        self.assertEqual(cost.report()["unresolved_cny"], "2.12992000")

    def test_read_only_window_can_stop_before_another_dispatch(self):
        checked = dict(self.initial, verification="not_run")
        result, replies, observations = self.exchange([
            self.window, self.exhausted, ("checked", checked), ("finish", dict(ok=True, posts=1, outcome="unchanged"))])
        self.assertEqual(result, (None, dict(checked, stop="time_budget"), "incomplete"))
        self.assertEqual(replies, [b"ok", b"{}", b"time_budget", b"ok", b"ok"])
        self.assertEqual(observations, [])

    def test_failure_requires_explicit_followup_time_and_remaining_requests(self):
        failure = dict(run=1, request=1, code="length", dispatches=1, can_continue=True)
        checked = ("checked", dict(self.initial, verification="not_run"))
        finish = ("finish", dict(ok=True, posts=1, outcome="unchanged"))
        for text, remaining, eligible in [(None, 121, True), ("inspect", 120, True), ("inspect", 121, False)]:
            with self.subTest(text=text, remaining=remaining, eligible=eligible):
                result, replies, _ = self.exchange([
                    ("model_failure", dict(failure, can_continue=eligible)), checked, finish],
                    remaining, followup=text)
                self.assertEqual(result[2], "incomplete")
                self.assertEqual(result[1]["stop"], "model_failure")
                self.assertEqual(replies[2], b"review")
        second = dict(failure, run=2, dispatches=2, code="protocol", can_continue=False)
        result, replies, _ = self.exchange([
            ("model_failure", failure), self.window, self.model, ("model_failure", second),
            checked, ("finish", dict(finish[1], posts=2))], 121, followup="inspect", posts=2)
        self.assertEqual(replies[2:6], [b"continue", b"ok", b"{}", b"review"])
        self.assertEqual(self.grants[1], dict(requests_after_this=0, work_ms=121000, work_limit="outer_deadline"))
        self.assertEqual(result[2], "incomplete")

    def test_followup_preparation_can_use_up_the_last_model_window(self):
        failure = dict(run=1, request=1, code="length", dispatches=1, can_continue=True)
        checked = dict(self.initial, verification="not_run")
        # Initial dispatch, handoff permission, then the new task's own window.
        with patch("isolated.WorkBudget.model", side_effect=[True, True, False]):
            result, replies, _ = self.exchange([
                ("model_failure", failure), self.window, self.exhausted, ("checked", checked),
                ("finish", dict(ok=True, posts=1, outcome="unchanged"))], followup="inspect")
        self.assertEqual(result, (None, dict(checked, stop="time_budget"), "incomplete"))
        self.assertEqual(replies[2:4], [b"continue", b"time_budget"])

    def test_mismatched_failure_cannot_restart_or_approve_delivery(self):
        failed = dict(run=1, request=1, dispatches=1, code="protocol", can_continue=True)
        for override in [dict(run=2), dict(run=True), dict(dispatches=2), dict(dispatches=True),
                         dict(request=0), dict(code="bad text"), dict(can_continue=1)]:
            with self.subTest(override=override), self.assertRaisesRegex(client.Stopped, "model failure mismatch"):
                self.exchange([("model_failure", dict(failed, **override))], 121, followup="inspect")
        interruption = ("model_failure", failed)
        for events in [[self.command, interruption], [interruption, interruption],
                       [interruption, self.command], [interruption, self.model]]:
            with self.subTest(events=events), self.assertRaises(client.Stopped):
                self.exchange(events, 121, followup="inspect")
        with self.assertRaisesRegex(client.Stopped, "budget mismatch"):
            self.exchange([interruption, ("exhausted", dict(stop="step_budget", dispatches=1))],
                          121, followup="inspect")

    def test_refused_command_preserves_the_same_batch_edit_for_review(self):
        edited = dict(version="b"*64, revision=1, changed=["a"])
        current = dict(edited, changed=[])
        checked = dict(current, verification="not_run")
        offer = dict(patch="diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1 +1 @@\n-old\n+new\n",
                     operations=[["a", "a"]], verified=False)
        staged = hashlib.sha256(offer["patch"].encode()).hexdigest()
        result, replies, observations = self.exchange([
            ("begin", dict(self.initial, request=2, name="write_file",
                           arguments=json.dumps(dict(path="a", content="new\n", overwrite=True)))),
            ("observed", dict(edited, request=2, ok=True, output='{"applied":true}')),
            ("begin", dict(self.command[1], **current)),
            ("observed", dict(current, request=3, ok=False, output="denied")),
            self.exhausted, ("checked", checked), ("publish", offer),
            ("finish", dict(ok=True, posts=1, outcome="staged", staged=staged))],
            remaining=121, timeout=180000)
        self.assertEqual(result, (offer, dict(checked, stop="time_budget"), "incomplete"))
        self.assertEqual(replies, [b"ok", b"{}", b"yes", b"ok", b"time_budget", b"time_budget",
                                   b"ok", b"ok", b"yes"])
        self.assertEqual([o.get("stop") for o in observations], [None, "time_budget"])

    def test_only_clean_rejection_can_return_an_observed_prior_revision(self):
        import isolated
        edited = dict(version="b"*64, revision=1)
        last = dict(version=None, revision=2, version_error="bad path")
        events = [self.command, ("observed", dict(edited, request=3, ok=True, output="{}")),
                  ("begin", dict(self.command[1], **edited, request=4)),
                  ("observed", dict(last, request=4, ok=False, output="{}")),
                  ("exhausted", dict(stop="step_budget", dispatches=1))]
        prior = dict(edited, delta={"a": "private_after_image"})
        end = dict(ok=False, candidate_rejected=True, outcome="none", started=0,
                   posts=1, stop="review_failed", previous=prior)
        clean = dict(ok=True, exit=1, reason="exited")

        def finish(result=end, cleanup=clean):
            return self.exchange([*events, ("finish", result)], remaining=121, cleanup=cleanup)[0]

        history = finish()
        self.assertIsInstance(history, isolated.PriorRevision)
        self.assertEqual(history.observation, dict(edited, run=1, request=3))
        for update in [dict(candidate_rejected=False), dict(stop="worker_cleanup_failed"),
                       dict(started=1), dict(posts=2), dict(ok=True), dict(outcome="staged")]:
            with self.subTest(update=update), self.assertRaises(client.Stopped):
                finish(dict(end, **update))
        for update in [dict(ok=False), dict(exit=0), dict(reason="disconnect")]:
            with self.subTest(update=update), self.assertRaises(client.Stopped):
                finish(cleanup=dict(clean, **update))
        for update in [dict(revision=2), dict(revision=True), dict(version="c"*64)]:
            with self.subTest(update=update), self.assertRaisesRegex(ValueError, "historical revision"):
                finish(dict(end, previous=dict(prior, **update)))

    def test_late_or_unconfirmed_work_cannot_end_the_task(self):
        answer = ("answer", dict(answer="done", dispatches=1))
        for remaining, events, reason in [
                (120, [self.exhausted], "budget mismatch"),
                (121, [self.window, self.exhausted], "budget mismatch"),
                (120, [self.window, ("exhausted", dict(stop="time_budget", dispatches=2))], "budget mismatch"),
                (120, [self.window, ("exhausted", dict(stop="time_budget", dispatches=True))], "budget mismatch"),
                (120, [("answer", dict(answer="done", dispatches=True))], "answer mismatch"),
                (120, [self.window, self.exhausted, ("checked", dict(self.initial, verification="not_run")),
                       ("finish", dict(ok=True, posts=True, outcome="unchanged"))], "incomplete submission"),
                (120, [self.window, self.model], "dispatch mismatch"),
                (120, [self.window, answer], "answer mismatch"),
                (121, [self.window, self.command, self.model], "dispatch mismatch"),
                (120, [self.window, self.command, self.exhausted], "budget mismatch"),
                (121, [self.command, answer], "answer mismatch"),
                (121, [self.command, ("checked", dict(self.initial, verification="not_run"))],
                 "unexpected candidate check"),
                (120, [self.command, ("observed", dict(self.initial, request=3, ok=True, output="{}"))],
                 "unexpected action after cutoff")]:
            with self.subTest(remaining=remaining, events=events), self.assertRaisesRegex(client.Stopped, reason):
                self.exchange(events, remaining)


if __name__ == "__main__":
    unittest.main()
