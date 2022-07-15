import io
import unittest
import re
import os
import datetime
import sys
from unittest.mock import patch, mock_open, MagicMock

import eumdac
from eumdac.cli import cli
from eumdac.collection import Collection


class CliExit(Exception):
    pass


class CliError(Exception):
    pass


class TestCommandLineInterface(unittest.TestCase):
    credentials = ("abc", "xyz")

    def setUp(self):
        super().setUp()
        self.patch_argv()
        self.cli = cli
        self.get_mock("argparse.ArgumentParser.exit", new=MagicMock(side_effect=CliExit))
        self.mock_error = self.get_mock(
            "argparse.ArgumentParser.error", new=MagicMock(side_effect=CliError)
        )
        self.mock_stdin = self.get_mock("eumdac.cli.sys.stdin", new_callable=mock_open())
        self.mock_stdin.isatty.return_value = False

    def patch_argv(self):
        patcher = patch.object(sys, "argv", ["eumdac"])
        patcher.start()
        self.addCleanup(patcher.stop)

    def get_mock(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def test_search_timeliness(self):
        command_line = [
            "search",
            "-c",
            "EO:EUM:DAT:0409",
            "-s",
            "2022-07-01",
            "-e",
            "2022-07-01T03",
            "--limit",
            "3",
        ]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line + ["--timeliness", "NR"])
            self.assertRegex(
                mock_stdout.getvalue(),
                "(.*?_NR_.*?(\r)?\n){3}",
                "Expected NR products were not received",
            )
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line + ["--timeliness", "NT"])
            self.assertRegex(
                mock_stdout.getvalue(),
                "(.*?_NT_.*?(\r)?\n){3}",
                "Expected NT products were not received",
            )

    def test_search_orbit_number(self):
        command_line = [
            "search",
            "-c",
            "EO:EUM:DAT:0409",
            "-s",
            "2022-07-01",
            "-e",
            "2022-07-01T03",
            "--limit",
            "100",
        ]
        num_full_query_output_lines: int = 0
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            output = mock_stdout.getvalue()
            self.assertRegex(output, "(.*?.SEN3(\r)?\n)+", "Products not received")
            num_full_query_output_lines = len(output.split("\n"))

        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line + ["--orbit", "33172"])
            output = mock_stdout.getvalue()
            self.assertRegex(output, "(.*?.SEN3(\r)?\n)+", "Products not received")
            self.assertGreater(num_full_query_output_lines, len(output.split("\n")))
