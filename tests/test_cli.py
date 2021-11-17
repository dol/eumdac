import io
import unittest
import re
import os
import datetime
from unittest.mock import patch, mock_open, MagicMock

import eumidas
from eumidas.cli import cli
from eumidas.collection import Collection
from eumidas.product import Product


class StreamRecorder(io.StringIO):
    def clear(self):
        self.seek(0)
        self.truncate(0)


class CliExit(Exception):
    pass


class CliError(Exception):
    pass


class TestCommandLineInterface(unittest.TestCase):
    credentials = ("abc", "xyz")

    def setUp(self):
        super().setUp()
        self.cli = cli
        self.get_mock("argparse.ArgumentParser.exit", new=MagicMock(side_effect=CliExit))
        self.mock_error = self.get_mock(
            "argparse.ArgumentParser.error", new=MagicMock(side_effect=CliError)
        )
        self.mock_stdin = self.get_mock("sys.stdin", new_callable=mock_open())
        self.mock_stdout = self.get_mock("sys.stdout", new_callable=StreamRecorder)
        self.mock_stderr = self.get_mock("sys.stderr", new_callable=StreamRecorder)

    def get_mock(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    @patch("pathlib.Path.open", new_callable=mock_open)
    def test_set_credentials(self, mock_path_open):
        consumer_key, consumer_secret = self.credentials
        command_line = ["--set-credentials", consumer_key, consumer_secret]
        with self.assertRaises(CliExit):
            self.cli(command_line)
        mock_path_open.return_value.__enter__().write.assert_called_once_with(
            f"{consumer_key},{consumer_secret}"
        )
        self.assertRegex(self.mock_stdout.getvalue(), r"Written file .*/\.eumidas/credentials")

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_list_collections(self, mock_DataStore, mock_AccessToken, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        collection = MagicMock(spec=Collection)
        collection.__str__.return_value = "MockCollection"
        collection.title = "MockTitle"
        mock_DataStore.return_value.collections = [collection]
        command_line = ["--collections"]
        with self.assertRaises(CliExit):
            self.cli(command_line)
        self.assertRegex(self.mock_stdout.getvalue(), "MockCollection - MockTitle")
        mock_AccessToken.assert_called_once_with(self.credentials)
        mock_DataStore.assert_called_once_with(mock_AccessToken.return_value)

    def test_print_help(self):
        command_line = ["--help"]
        with self.assertRaises(CliExit):
            self.cli(command_line)
        regex = re.compile(f"usage: (.*{os.linesep})+Eumetsat Data Services Client", re.MULTILINE)
        self.assertRegex(self.mock_stdout.getvalue(), regex)

        # print help if no argument is given
        self.mock_stdout.clear()
        command_line = []
        self.cli(command_line)
        self.assertRegex(self.mock_stdout.getvalue(), regex)

    def test_print_version(self):
        command_line = ["--version"]
        with self.assertRaises(CliExit):
            self.cli(command_line)
        self.assertRegex(self.mock_stdout.getvalue(), re.escape(eumidas.__version__))

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_describe_collection(self, mock_DataStore, mock_AccessToken, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        collection = MagicMock(spec=Collection)
        collection.__str__.return_value = "MockCollection"
        collection.title = "MockTitle"
        collection.abstract = "MockAbstract"
        mock_DataStore.return_value.get_collection.return_value = collection
        command_line = ["describe", "-c", "MockCollection"]
        self.cli(command_line)
        regex = re.compile(f"MockCollection.*MockTitle(.*{os.linesep})+MockAbstract", re.MULTILINE)
        self.assertRegex(self.mock_stdout.getvalue(), regex)
        mock_DataStore.return_value.get_collection.assert_called_once_with("MockCollection")
        mock_AccessToken.assert_called_once_with(self.credentials)
        mock_DataStore.assert_called_once_with(mock_AccessToken.return_value)

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_describe_product(self, mock_DataStore, mock_AccessToken, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        product = MagicMock(spec=Product)
        product.__str__.return_value = "MockProduct"
        product.collection = "MockCollection"
        product.satellite = "MockSatellite"
        product.instrument = "MockInstrument"
        product.sensing_start = datetime.datetime(2020, 1, 1)
        product.sensing_end = datetime.datetime(2020, 1, 2)
        product.size = 123456
        mock_DataStore.return_value.get_product.return_value = product
        expected_lines = [
            "MockCollection - MockProduct",
            "Mission: MockSatellite",
            "Instrument: MockInstrument",
            "Sensing Start: 2020-01-01T00:00:00.000Z",
            "Sensing End: 2020-01-02T00:00:00.000Z",
            "Size: 123456 KB",
            "",
        ]
        expected_output = os.linesep.join(expected_lines)
        command_line = ["describe", "-c", "MockCollection", "-p", "MockProduct"]
        self.cli(command_line)
        self.assertEqual(self.mock_stdout.getvalue(), expected_output)
        mock_DataStore.return_value.get_product.assert_called_once_with(
            "MockCollection", "MockProduct"
        )
        mock_AccessToken.assert_called_once_with(self.credentials)
        mock_DataStore.assert_called_once_with(mock_AccessToken.return_value)

    @patch("eumidas.cli.pathlib.Path.read_text")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_load_credentials(self, mock_DataStore, mock_AccessToken, mock_read_text):
        mock_read_text.return_value = "CONSUMER_KEY,CONSUMER_SECRET"
        mock_DataStore.return_value.collections = []
        command_line = ["--collections"]
        with self.assertRaises(CliExit):
            self.cli(command_line)
        mock_AccessToken.assert_called_once_with(("CONSUMER_KEY", "CONSUMER_SECRET"))

    @patch("eumidas.cli.pathlib.Path.read_text")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_load_credentials_file_not_found(
        self, mock_DataStore, mock_AccessToken, mock_read_text
    ):
        mock_read_text.side_effect = FileNotFoundError
        command_line = ["--collections"]
        with self.assertRaises(CliError):
            self.cli(command_line)
        self.mock_error.assert_called_once_with("No credentials found! Please set credentials!")

    @patch("eumidas.cli.pathlib.Path.read_text")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_load_credentials_corrupted_file(
        self, mock_DataStore, mock_AccessToken, mock_read_text
    ):
        mock_read_text.return_value = "corrupted!"
        mock_DataStore.return_value.collections = []
        command_line = ["--collections"]
        with self.assertRaises(CliError):
            self.cli(command_line)
        self.mock_error.assert_called_once()

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_search(self, mock_DataStore, mock_AccessToken, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        mock_collection = MagicMock(spec=Collection)
        mock_collection.search.return_value = [
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301121500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301120000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301114500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301113000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301111500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301110000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301104500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301103000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301101500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301100000.000000000Z-NA",
        ]
        mock_DataStore.return_value.get_collection.return_value = mock_collection
        command_line = [
            "search",
            "-s",
            "2020-03-01",
            "-e",
            "2020-03-01T12:15",
            "-c",
            "EO:EUM:DAT:MSG:CLM",
            "--limit",
            "3",
        ]
        self.cli(command_line)
        expected_lines = [
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301121500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301120000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301114500.000000000Z-NA",
            "",
        ]
        expected_output = os.linesep.join(expected_lines)
        self.assertEqual(self.mock_stdout.getvalue(), expected_output)
