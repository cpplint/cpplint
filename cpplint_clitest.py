#!/usr/bin/env python3
#
# Copyright (c) 2009 Google Inc. All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are
# met:
#
#    * Redistributions of source code must retain the above copyright
# notice, this list of conditions and the following disclaimer.
#    * Redistributions in binary form must reproduce the above
# copyright notice, this list of conditions and the following disclaimer
# in the documentation and/or other materials provided with the
# distribution.
#    * Neither the name of Google Inc. nor the names of its
# contributors may be used to endorse or promote products derived from
# this software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
# "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
# LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
# A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
# OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
# SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
# LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
# DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
# THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
# (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
# OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

"""Command Line interface integration test for cpplint.py."""

import glob
import io
import os
import shutil
import subprocess
import sys
import textwrap
import xml.etree.ElementTree as ET

import pytest
from testfixtures import compare  # type: ignore[import-untyped]

import cpplint  # noqa: F401

BASE_CMD = sys.executable + " " + os.path.abspath("./cpplint.py ")


def run_shell_command(cmd: str, args: str, cwd: str = ".") -> tuple[int, bytes, bytes]:
    """Executes a command

    Args:
        cmd: A string to execute.
        args: A string with arguments to the command.
        cwd: from which folder to run.
    """
    cmd, args = cmd.split(), args.replace('"', "").split()  # type: ignore[assignment]
    proc = subprocess.run(cmd + args, cwd=cwd, capture_output=True, check=False)
    out, err = proc.stdout, proc.stderr

    # Make output system-agnostic, aka support Windows
    if os.sep == "\\":
        # TODO(aaronliu0130): Support scenario with multiple input names
        # We currently only support the last arguments as the input name
        # to prevent accidentally replacing sed tests.
        # Fixing would likely need coding an internal "replace slashes" option for cpplint itself.
        win_path = (os.path.dirname(args[-1]) + "\\").encode()
        good_path = win_path.replace(b"\\", b"/")
        out, err = out.replace(win_path, good_path), err.replace(win_path, good_path)
    if os.linesep == "\r\n":
        out, err = out.replace(b"\r\n", b"\n"), err.replace(b"\r\n", b"\n")

    # print(err) # to get the output at time of test
    return proc.returncode, out, err


def test_help():
    (status, out, err) = run_shell_command(BASE_CMD, "--help")
    assert status == 0
    assert out == b""
    assert err.startswith(b"\nSyntax: cpplint")


class TemporaryFolderClassSetup:
    @pytest.fixture(autouse=True, scope="class")
    @classmethod
    def set_up_temp_root(cls, request, tmp_path_factory) -> str:
        root = os.fspath(tmp_path_factory.mktemp(request.cls.__name__))
        request.cls._root = root
        return root


class DefCheckBase(TemporaryFolderClassSetup):
    """
    Regression tests: The test starts a filetreewalker scanning for files name *.def
    Such files are expected to have as first line the argument
    to a cpplint invocation from within the same directory, as second line the
    expected status code, then the line count of stdout lines,
    then the stdout lines, and all other lines the expected
    systemerr output (two blank lines at end).
    """

    @pytest.fixture(autouse=True, scope="class")
    @classmethod
    def set_up(cls, request, set_up_temp_root):
        """setup tmp folder for testing with samples and custom additions by subclasses"""
        root = request.cls._root
        shutil.copytree("samples", os.path.join(root, "samples"))
        request.cls.prepare_directory(root)

    @classmethod
    def prepare_directory(cls, root):
        """Override in subclass to manipulate temporary samples root folder before tests"""
        pass

    def get_extra_command_args(self, cwd):
        """Override in subclass to add arguments to command"""
        return ""

    def check_all_in_folder(self, folder_name, expected_defs):
        # uncomment to show complete diff
        # self.maxDiff = None
        count = 0
        for dirpath, _, fnames in os.walk(folder_name):
            for f in fnames:
                if f.endswith(".def"):
                    count += 1
                    self.check_def(os.path.join(dirpath, f))
        assert count == expected_defs

    def check_def(self, path):
        """runs command and compares to expected output from def file"""
        # self.maxDiff = None # to see full diff
        with open(path, "rb") as file_handle:
            data = file_handle.readlines()
            stdout_lines = int(data[2])
            filenames = data[0].decode("utf8").strip()
            args, _, filenames = filenames.rpartition(" ")
            if "*" in filenames:
                rel_cwd = os.path.dirname(path)
                filenames = " ".join(
                    filename[len(rel_cwd) + 1 :]
                    for filename in glob.glob(rel_cwd + "/" + filenames)
                )
            args += " " + filenames
            self._run_and_compare(
                path,
                args,
                int(data[1]),
                [line.decode("utf8").strip() for line in data[3 : 3 + stdout_lines]],
                [line.decode("utf8").strip() for line in data[3 + stdout_lines :]],
            )

    def _run_and_compare(self, definition_file, args, expected_status, expected_out, expected_err):
        rel_cwd = os.path.dirname(definition_file)
        cmd = BASE_CMD + self.get_extra_command_args(rel_cwd)
        cwd = os.path.join(self._root, rel_cwd)
        # command to reproduce, do not forget first two lines have special meaning
        print("\ncd " + cwd + " && " + cmd + " " + args + " 2> <filename>")
        (status, out, err) = run_shell_command(cmd, args, cwd)
        assert expected_status == status, f"bad command status {status}"
        prefix = f"Failed check in {cwd} comparing to {definition_file} for command: {cmd}"
        compare("\n".join(expected_err), err.decode("utf8"), prefix=prefix, show_whitespace=True)
        compare("\n".join(expected_out), out.decode("utf8"), prefix=prefix, show_whitespace=True)


class TestNoRepoSignature(DefCheckBase):
    """runs in a temporary folder (under /tmp in linux) without any .git/.hg/.svn file"""

    def get_extra_command_args(self, cwd):
        return f" --repository {self._root} "

    @pytest.mark.parametrize(
        ("folder", "case"),
        [
            (folder, case[:-4])
            for folder in ["chromium", "vlc", "silly", "boost", "protobuf", "codelite", "v8"]
            for case in os.listdir(f"./samples/{folder}-sample")
            if case.endswith(".def")
        ],
    )
    @pytest.mark.timeout(180)
    def test_samples(self, folder, case):
        self.check_def(os.path.join(f"./samples/{folder}-sample", case + ".def"))


class TestGitRepoSignature(DefCheckBase):
    """runs in a temporary folder with .git file"""

    @classmethod
    def prepare_directory(cls, root):
        with open(os.path.join(root, ".git"), "a"):
            pass

    def test_codelite_sample(self):
        self.check_all_in_folder("./samples/codelite-sample", 1)


class TestMercurialRepoSignature(DefCheckBase):
    """runs in a temporary folder with .hg file"""

    @classmethod
    def prepare_directory(cls, root):
        with open(os.path.join(root, ".hg"), "a"):
            pass

    def test_codelite_sample(self):
        self.check_all_in_folder("./samples/codelite-sample", 1)


class TestSvnRepoSignature(DefCheckBase):
    """runs in a temporary folder with .svn file"""

    @classmethod
    def prepare_directory(cls, root):
        with open(os.path.join(root, ".svn"), "a"):
            pass

    def test_codelite_sample(self):
        self.check_all_in_folder("./samples/codelite-sample", 1)


# Tests for third_party_headers option
def test_third_party_headers_default(tmp_path):
    # By default, headers with uppercase letters are treated as third-party and not flagged
    cpp = tmp_path / "test.cpp"
    cpp.write_text(
        textwrap.dedent("""
        // Copyright 2025 cpplint
        #include "Foo.h"
        int main() { return 0; }
    """)
    )
    status, out, err = run_shell_command(BASE_CMD, f"{cpp.name}", cwd=str(tmp_path))
    assert status == 0, f"stdout\n{out.decode('utf-8')}\nstderr\n{err.decode('utf-8')}"
    # No include_subdir warning
    assert b"build/include_subdir" not in err


def test_third_party_headers_override(tmp_path):
    # Override third_party_headers so Foo.h is not recognized as third-party
    cpp = tmp_path / "test.cpp"
    cpp.write_text(
        textwrap.dedent("""
        // Copyright 2025 cpplint
        #include "Foo.h"
    """)
    )
    # Use a pattern that matches nothing
    flag = "--third_party_headers=^Bar.h$"
    status, out, err = run_shell_command(BASE_CMD, f"{flag} {cpp.name}", cwd=str(tmp_path))
    # Expect a warning about include_subdir
    assert status == 1, f"stdout\n{out.decode('utf-8')}\nstderr\n{err.decode('utf-8')}"
    assert b"build/include_subdir" in err


def test_third_party_headers_config(tmp_path):
    # Override third_party_headers via config file so Foo.h is not recognized as third-party
    cpp = tmp_path / "test.cpp"
    cpp.write_text(
        textwrap.dedent("""
        // Copyright 2025 cpplint
        #include "Foo.h"
    """)
    )
    # Write configuration file to override third_party_headers
    config = tmp_path / "CPPLINT.cfg"
    config.write_text("third_party_headers=^Bar.h$\n")
    status, out, err = run_shell_command(BASE_CMD, f"{cpp.name}", cwd=str(tmp_path))
    # Expect a warning about include_subdir due to override
    assert status == 1, f"stdout\n{out.decode('utf-8')}\nstderr\n{err.decode('utf-8')}"
    assert b"build/include_subdir" in err


@pytest.mark.parametrize(
    "pattern",
    ["[", "a{4294967296}", "(" * 600, "a{" + "9" * 4400 + "}"],
)
def test_invalid_exclude_files(tmp_path, pattern):
    (tmp_path / "sample.cc").touch()
    (tmp_path / "CPPLINT.cfg").write_text(f"exclude_files={pattern}\n")

    status, _, err = run_shell_command(BASE_CMD, "sample.cc", cwd=str(tmp_path))

    assert status != 0
    assert f"Invalid exclude_files pattern {pattern!r} in ".encode() in err
    assert b"CPPLINT.cfg:" in err
    assert b"Traceback" not in err
    assert len(err.splitlines()) == 1


@pytest.mark.parametrize("pattern", ["[", "(?\x01)", "(" * 600, "a{" + "9" * 4400 + "}"])
def test_invalid_exclude_files_keeps_linting_siblings(tmp_path, pattern):
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "CPPLINT.cfg").write_text(f"exclude_files={pattern}\n")
    (bad / "skip.cc").touch()
    (tmp_path / "check.cc").touch()

    status, _, err = run_shell_command(
        BASE_CMD, "--output=junit bad/skip.cc check.cc", cwd=str(tmp_path)
    )

    assert status != 0
    suite = ET.fromstring(err)
    assert suite.get("errors") == "1"
    assert "Invalid exclude_files pattern" in suite.findtext("testcase/error", "")
    assert suite.find("testcase[@name='check.cc']/failure") is not None
    assert suite.get("failures") == "1"


def test_invalid_exclude_files_escapes_config_path_for_junit(tmp_path, monkeypatch):
    bad = tmp_path / "bad\ufffe"
    cfg_file = str(bad / "CPPLINT.cfg")
    real_isfile = os.path.isfile

    def fake_isfile(path):
        return str(path) == cfg_file or real_isfile(path)

    def fake_open(path, *args, **kwargs):
        assert str(path) == cfg_file
        return io.StringIO("exclude_files=[\n")

    monkeypatch.setattr(cpplint.os.path, "isfile", fake_isfile)
    monkeypatch.setattr(cpplint, "open", fake_open, raising=False)

    state = cpplint._cpplint_state
    old_format = state.output_format
    old_errors = state._junit_errors
    old_failures = state._junit_failures
    old_error_count = state.error_count
    old_errors_by_category = state.errors_by_category.copy()
    try:
        state.SetOutputFormat("junit")
        state._junit_errors = []
        state._junit_failures = []

        assert not cpplint.ProcessConfigOverrides(str(bad / "skip.cc"))
        xml_text = state.FormatJUnitXML()
    finally:
        state.SetOutputFormat(old_format)
        state._junit_errors = old_errors
        state._junit_failures = old_failures
        state.error_count = old_error_count
        state.errors_by_category = old_errors_by_category

    suite = ET.fromstring(xml_text)
    error_text = suite.findtext("testcase/error", "")
    assert "Invalid exclude_files pattern" in error_text
    assert "\\ufffe" in error_text


def test_github_output(tmp_path):
    cpp = tmp_path / "test.cpp"
    cpp.write_text("// Copyright 2026 cpplint\nint main() {\n  return 0; \n}\n")

    status, out, err = run_shell_command(BASE_CMD, "--output=github test.cpp", cwd=str(tmp_path))

    assert status == 1
    assert err == b""
    assert out == (
        b"::warning file=test.cpp,line=3,title=cpplint::"
        b"Line ends in whitespace.  Consider deleting these extra spaces.  "
        b"[whitespace/end_of_line] [4]\n"
    )


@pytest.mark.parametrize("with_bom", [False, True])
def test_utf8_bom_before_first_include(tmp_path, with_bom):
    """A BOM must not hide the first include from the own-header check."""
    (tmp_path / "sample.h").write_text("// Copyright 2026\n", encoding="utf-8")
    source = tmp_path / "sample.cc"
    bom = b"\xef\xbb\xbf" if with_bom else b""
    source.write_bytes(bom + b'#include "sample.h"\n')

    status, out, err = run_shell_command(
        BASE_CMD,
        f"--filter=-,+build/include,-build/include_subdir {source.name}",
        cwd=str(tmp_path),
    )
    assert status == 0, (out, err)
    assert b"[build/include]" not in err


@pytest.mark.parametrize("with_bom", [False, True])
def test_utf8_bom_still_reports_missing_own_header(tmp_path, with_bom):
    """Stripping the signature must not disable legitimate own-header errors."""
    (tmp_path / "sample.h").write_text("// Copyright 2026\n", encoding="utf-8")
    source = tmp_path / "sample.cc"
    bom = b"\xef\xbb\xbf" if with_bom else b""
    source.write_bytes(bom + b'#include "unrelated.h"\n')

    status, out, err = run_shell_command(
        BASE_CMD,
        f"--filter=-,+build/include,-build/include_subdir {source.name}",
        cwd=str(tmp_path),
    )
    assert status == 1, (out, err)
    assert b"[build/include]" in err


if __name__ == "__main__":
    pytest.main([__file__])
